from __future__ import annotations

import csv
import io
import json
import os
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel

from server.auth import current_user
from server.db import db
from server.llm import embed_texts

router = APIRouter(prefix="/documents")

MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MB
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200
EMBED_BATCH_SIZE = 16
EMPTY_PARSED_MARKER = "[no extractable text]"

# Extensions we know how to extract text from. Files outside this list are
# accepted but stored with a placeholder + 0 chunks (so the upload doesn't fail).
TEXT_EXTRACTABLE_EXTS = {
    ".pdf", ".docx", ".pptx", ".xlsx",
    ".csv", ".tsv", ".txt", ".md", ".markdown", ".log", ".rst",
    ".html", ".htm", ".xml", ".json", ".yaml", ".yml",
    ".py", ".js", ".ts", ".sql", ".sh",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".svg"}


class DocumentOut(BaseModel):
    doc_id: str
    filename: str
    content_type: str | None
    size_bytes: int | None
    uploaded_at: str
    chunk_count: int = 0


def _extract_pdf(body: bytes) -> str:
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(body))
    pages: list[str] = []
    for page in reader.pages:
        try:
            t = page.extract_text() or ""
        except Exception:
            t = ""
        if t.strip():
            pages.append(t)
    return "\n\n".join(pages).strip()


def _extract_docx(body: bytes) -> str:
    import docx  # python-docx
    doc = docx.Document(io.BytesIO(body))
    parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            parts.append("\t".join(c.text for c in row.cells))
    return "\n".join(parts).strip()


def _extract_pptx(body: bytes) -> str:
    from pptx import Presentation
    prs = Presentation(io.BytesIO(body))
    parts: list[str] = []
    for i, slide in enumerate(prs.slides, start=1):
        parts.append(f"--- Slide {i} ---")
        for shape in slide.shapes:
            if hasattr(shape, "text") and shape.text and shape.text.strip():
                parts.append(shape.text)
    return "\n".join(parts).strip()


def _extract_xlsx(body: bytes) -> str:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(body), data_only=True, read_only=True)
    parts: list[str] = []
    for sheet in wb.worksheets:
        parts.append(f"--- Sheet: {sheet.title} ---")
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if c is None else str(c) for c in row]
            if any(c.strip() for c in cells):
                parts.append("\t".join(cells))
    return "\n".join(parts).strip()


def _extract_csv_tsv(body: bytes, delim: str) -> str:
    text = body.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    return "\n".join("\t".join(row) for row in reader).strip()


def _extract_plaintext(body: bytes) -> str:
    return body.decode("utf-8", errors="replace").strip()


def _extract_html(body: bytes) -> str:
    text = body.decode("utf-8", errors="replace")
    try:
        from bs4 import BeautifulSoup
        return BeautifulSoup(text, "html.parser").get_text("\n", strip=True)
    except Exception:
        # Fallback: dumb tag-stripper
        return re.sub(r"<[^>]+>", " ", text).strip()


def _extract_json(body: bytes) -> str:
    try:
        return json.dumps(json.loads(body.decode("utf-8")), indent=2)
    except Exception:
        return body.decode("utf-8", errors="replace").strip()


def _extract_text(filename: str, content_type: str, body: bytes) -> str:
    """Dispatch on extension. Returns parsed text (possibly empty)."""
    ext = os.path.splitext(filename.lower())[1]
    try:
        if ext == ".pdf":
            return _extract_pdf(body)
        if ext == ".docx":
            return _extract_docx(body)
        if ext == ".pptx":
            return _extract_pptx(body)
        if ext == ".xlsx":
            return _extract_xlsx(body)
        if ext == ".csv":
            return _extract_csv_tsv(body, ",")
        if ext == ".tsv":
            return _extract_csv_tsv(body, "\t")
        if ext in {".html", ".htm", ".xml"}:
            return _extract_html(body)
        if ext == ".json":
            return _extract_json(body)
        if ext in TEXT_EXTRACTABLE_EXTS:
            return _extract_plaintext(body)
        if ext in IMAGE_EXTS:
            # No OCR yet — store metadata only. Future: caption via multimodal model.
            return ""
        # Unknown extension: try plaintext as a best-effort, swallow errors.
        return _extract_plaintext(body)
    except Exception as e:
        # Don't fail the upload — store the file with no chunks and let the
        # user retry or try a different format.
        print(f"[documents] extract failed for {filename} ({ext}): {e}")
        return ""


def _chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """Plain character-based sliding window. Cheap and good enough for v1."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    chunks: list[str] = []
    stride = max(size - overlap, 1)
    i = 0
    n = len(text)
    while i < n:
        chunks.append(text[i : i + size])
        i += stride
    return chunks


@router.get("", response_model=list[DocumentOut])
async def list_documents(email: str = Depends(current_user)) -> list[DocumentOut]:
    rows = await db.fetch(
        email,
        """
        SELECT d.doc_id, d.filename, d.content_type, d.size_bytes, d.uploaded_at,
               (SELECT COUNT(*) FROM document_chunks c WHERE c.doc_id = d.doc_id) AS chunk_count
        FROM documents d
        WHERE d.deleted = FALSE
        ORDER BY d.uploaded_at DESC
        """,
    )
    return [
        DocumentOut(
            doc_id=str(r["doc_id"]),
            filename=r["filename"],
            content_type=r["content_type"],
            size_bytes=r["size_bytes"],
            uploaded_at=r["uploaded_at"].isoformat(),
            chunk_count=int(r["chunk_count"] or 0),
        )
        for r in rows
    ]


@router.post("", response_model=DocumentOut)
async def upload_document(
    file: UploadFile = File(...),
    session_id: str | None = Form(None),
    email: str = Depends(current_user),
) -> DocumentOut:
    """Parse PDF, chunk text, embed chunks, persist doc + chunks.

    TODO: move embeddings to a background task / job once we have throughput
    concerns. Today this blocks the request until everything is indexed.
    """
    content_type = (file.content_type or "").lower()
    filename = file.filename or "untitled"

    body = await file.read()
    size = len(body)
    if size > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"File too large ({size} bytes). Limit is {MAX_UPLOAD_BYTES} bytes.",
        )

    # 1) Extract text — any format, never raises. Returns empty string if we
    # don't have a parser (e.g. images today) or extraction fails.
    parsed_text = _extract_text(filename, content_type, body)

    # 2) Chunk
    chunks = _chunk_text(parsed_text) if parsed_text else []

    # 3) Embed (batched) — only if we actually have chunks
    embeddings: list[list[float]] = []
    if chunks:
        try:
            for i in range(0, len(chunks), EMBED_BATCH_SIZE):
                batch = chunks[i : i + EMBED_BATCH_SIZE]
                vectors = await embed_texts(batch)
                embeddings.extend(vectors)
        except Exception as e:
            raise HTTPException(
                status_code=502,
                detail=f"Embedding service error: {e}",
            )
        if len(embeddings) != len(chunks):
            raise HTTPException(
                status_code=500,
                detail="embedding count mismatch — refusing to persist partial state",
            )

    # 4) Persist doc + chunks in a single transaction. raw_bytes stores the
    # original file so users can click to view/download it from the library.
    async with db.acquire(email) as conn:
        doc_row = await conn.fetchrow(
            """
            INSERT INTO documents (
                user_email, filename, content_type, size_bytes, parsed_text, raw_bytes
            )
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING doc_id, filename, content_type, size_bytes, uploaded_at
            """,
            email,
            filename,
            file.content_type,
            size,
            parsed_text if parsed_text else EMPTY_PARSED_MARKER,
            body,
        )
        assert doc_row is not None
        doc_id = doc_row["doc_id"]

        if chunks:
            # asyncpg-friendly bulk insert via executemany. Cast embedding to ::vector
            # via the SQL text — we pass it as a Postgres array-formatted string.
            rows = [
                (
                    doc_id,
                    email,
                    idx,
                    chunk_text,
                    _format_pg_vector(embeddings[idx]),
                )
                for idx, chunk_text in enumerate(chunks)
            ]
            await conn.executemany(
                """
                INSERT INTO document_chunks (
                    doc_id, user_email, chunk_index, chunk_text, embedding
                )
                VALUES ($1, $2, $3, $4, $5::vector)
                """,
                rows,
            )

    # 5) If a session was specified, write a 'system' message + attach the doc
    # to the session so the upload event shows up in the chat scroll and the
    # doc is in-scope for retrieval on the next question.
    if session_id:
        n_chunks = len(chunks)
        size_kb = max(1, size // 1024)
        chunk_note = (
            f"{n_chunks} chunks indexed"
            if n_chunks > 0
            else "no text extracted (file stored, but won't show up in search)"
        )
        msg_text = f"Uploaded {filename} ({size_kb} KB, {chunk_note})."
        async with db.acquire(email) as conn:
            await conn.execute(
                """
                INSERT INTO messages (session_id, user_email, role, content)
                VALUES ($1, $2, 'system', $3)
                """,
                session_id, email, msg_text,
            )
            await conn.execute(
                """
                INSERT INTO session_documents (session_id, doc_id, user_email)
                VALUES ($1, $2, $3)
                ON CONFLICT (session_id, doc_id) DO NOTHING
                """,
                session_id, doc_row["doc_id"], email,
            )
            await conn.execute(
                "UPDATE sessions SET updated_at = now() WHERE session_id = $1",
                session_id,
            )

    return DocumentOut(
        doc_id=str(doc_row["doc_id"]),
        filename=doc_row["filename"],
        content_type=doc_row["content_type"],
        size_bytes=doc_row["size_bytes"],
        uploaded_at=doc_row["uploaded_at"].isoformat(),
        chunk_count=len(chunks),
    )


def _format_pg_vector(vec: list[float]) -> str:
    """pgvector accepts text in the form '[v1,v2,...]' when cast to ::vector."""
    return "[" + ",".join(f"{float(x):.7f}" for x in vec) + "]"


@router.get("/{doc_id}/download")
async def download_document(
    doc_id: str, email: str = Depends(current_user)
) -> Response:
    """Stream the original uploaded bytes back to the user.

    Content-Disposition is `inline` so PDFs / images / HTML render in the
    browser tab; binary formats (.xlsx, .docx, etc.) will download.
    """
    row = await db.fetchrow(
        email,
        """
        SELECT filename, content_type, raw_bytes
        FROM documents
        WHERE doc_id = $1 AND deleted = FALSE
        """,
        doc_id,
    )
    if row is None or row["raw_bytes"] is None:
        raise HTTPException(status_code=404, detail="document not found")
    return Response(
        content=bytes(row["raw_bytes"]),
        media_type=row["content_type"] or "application/octet-stream",
        headers={
            "Content-Disposition": f'inline; filename="{row["filename"]}"',
            "Cache-Control": "private, max-age=300",
        },
    )
