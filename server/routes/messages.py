from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.auth import current_user
from server.db import db
from server.llm import DEFAULT_CHAT_MODEL, chat_completion, embed_texts
from server.routes.usage import require_under_limit

router = APIRouter(prefix="/sessions")

TOP_K = 5
HISTORY_TURNS = 10  # how many prior (user+assistant) messages to include

SYSTEM_PROMPT = (
    "You are an assistant for ONEOK employees. Follow these rules in order:\n"
    "1. If the provided context contains the answer, use it and cite filenames "
    "inline like (Source: filename.pdf).\n"
    "2. If the provided context does NOT contain the answer, you may answer "
    "from your general knowledge. When you do, BEGIN your response with the "
    "exact line: \"(General knowledge — not from your documents.)\" on its own "
    "line, then answer.\n"
    "3. If part of the answer is in the documents and part is general "
    "knowledge, clearly label which is which.\n"
    "4. NEVER invent ONEOK-specific facts (operations, finances, personnel, "
    "internal policies, contracts). If asked about ONEOK-internal info not in "
    "the provided context, say: \"I don't have that information in your "
    "uploaded documents.\"\n"
    "5. Keep answers concise unless asked for detail."
)


class MessageIn(BaseModel):
    content: str


class CitedChunkOut(BaseModel):
    chunk_id: str
    doc_id: str
    filename: str
    chunk_text: str
    similarity: float


class MessageOut(BaseModel):
    message_id: str
    role: str
    content: str
    created_at: str
    cited_chunks: list[CitedChunkOut] = []


class PostMessageResponse(BaseModel):
    messages: list[MessageOut]
    session_title: str | None = None  # set if we auto-generated a new title


def _format_pg_vector(vec: list[float]) -> str:
    return "[" + ",".join(f"{float(x):.7f}" for x in vec) + "]"


@router.get("/{session_id}/messages", response_model=list[MessageOut])
async def list_messages(
    session_id: str, email: str = Depends(current_user)
) -> list[MessageOut]:
    async with db.acquire(email) as conn:
        rows = await conn.fetch(
            """
            SELECT message_id, role, content, created_at, cited_chunk_ids
            FROM messages
            WHERE session_id = $1
            ORDER BY created_at ASC
            """,
            session_id,
        )

        # Look up citation metadata for any assistant messages that have it.
        citation_map: dict[str, list[CitedChunkOut]] = {}
        all_chunk_ids: set[str] = set()
        for r in rows:
            ids = r["cited_chunk_ids"] or []
            for cid in ids:
                all_chunk_ids.add(str(cid))
        if all_chunk_ids:
            chunk_rows = await conn.fetch(
                """
                SELECT c.chunk_id, c.doc_id, c.chunk_text, d.filename
                FROM document_chunks c
                JOIN documents d ON d.doc_id = c.doc_id
                WHERE c.chunk_id = ANY($1::uuid[])
                """,
                list(all_chunk_ids),
            )
            by_id = {
                str(cr["chunk_id"]): {
                    "doc_id": str(cr["doc_id"]),
                    "filename": cr["filename"],
                    "chunk_text": cr["chunk_text"],
                }
                for cr in chunk_rows
            }
            for r in rows:
                ids = r["cited_chunk_ids"] or []
                if not ids:
                    continue
                citation_map[str(r["message_id"])] = [
                    CitedChunkOut(
                        chunk_id=str(cid),
                        doc_id=by_id[str(cid)]["doc_id"],
                        filename=by_id[str(cid)]["filename"],
                        chunk_text=by_id[str(cid)]["chunk_text"],
                        similarity=0.0,  # not stored historically
                    )
                    for cid in ids
                    if str(cid) in by_id
                ]

    return [
        MessageOut(
            message_id=str(r["message_id"]),
            role=r["role"],
            content=r["content"],
            created_at=r["created_at"].isoformat(),
            cited_chunks=citation_map.get(str(r["message_id"]), []),
        )
        for r in rows
    ]


@router.post("/{session_id}/messages", response_model=PostMessageResponse)
async def post_message(
    session_id: str, body: MessageIn, email: str = Depends(current_user)
) -> PostMessageResponse:
    """Append user msg, run RAG, append assistant reply, return both."""
    if not body.content.strip():
        raise HTTPException(status_code=400, detail="content cannot be empty")

    # Quota gate: reject before any LLM call if user is at 1M tokens.
    await require_under_limit(email)

    # 1) Insert the user message + grab session/history context (single txn).
    async with db.acquire(email) as conn:
        session_row = await conn.fetchrow(
            "SELECT session_id, title FROM sessions WHERE session_id = $1",
            session_id,
        )
        if session_row is None:
            raise HTTPException(status_code=404, detail="session not found")
        current_title = session_row["title"]

        user_row = await conn.fetchrow(
            """
            INSERT INTO messages (session_id, user_email, role, content)
            VALUES ($1, $2, 'user', $3)
            RETURNING message_id, role, content, created_at
            """,
            session_id,
            email,
            body.content,
        )

        # Prior turns for context (excludes the row we just inserted? include is fine —
        # the user message will be added explicitly to the LLM input below).
        history_rows = await conn.fetch(
            """
            SELECT role, content
            FROM messages
            WHERE session_id = $1 AND message_id <> $2
            ORDER BY created_at DESC
            LIMIT $3
            """,
            session_id,
            user_row["message_id"],
            HISTORY_TURNS * 2,
        )

        # Resolve which docs are in scope: explicitly attached → else all user docs.
        attached_rows = await conn.fetch(
            "SELECT doc_id FROM session_documents WHERE session_id = $1",
            session_id,
        )
        if attached_rows:
            doc_ids = [r["doc_id"] for r in attached_rows]
        else:
            all_docs = await conn.fetch(
                "SELECT doc_id FROM documents WHERE deleted = FALSE"
            )
            doc_ids = [r["doc_id"] for r in all_docs]

    # 2) Embed the user message (outside the txn — no DB needed).
    try:
        query_vectors = await embed_texts([body.content])
    except Exception as e:
        # If embeddings fail, write a graceful assistant error and bail.
        return await _persist_error_and_return(
            email,
            session_id,
            user_row,
            f"Embedding service unavailable: {e}",
        )
    query_vector = query_vectors[0] if query_vectors else None

    # 3) Retrieve top-K chunks (RLS filters by user).
    retrieved: list[dict] = []
    if query_vector and doc_ids:
        try:
            async with db.acquire(email) as conn:
                chunk_rows = await conn.fetch(
                    """
                    SELECT c.chunk_id, c.doc_id, c.chunk_text,
                           d.filename,
                           1 - (c.embedding <=> $1::vector) AS similarity
                    FROM document_chunks c
                    JOIN documents d ON d.doc_id = c.doc_id
                    WHERE c.doc_id = ANY($2::uuid[])
                    ORDER BY c.embedding <=> $1::vector
                    LIMIT $3
                    """,
                    _format_pg_vector(query_vector),
                    doc_ids,
                    TOP_K,
                )
            retrieved = [
                {
                    "chunk_id": str(r["chunk_id"]),
                    "doc_id": str(r["doc_id"]),
                    "filename": r["filename"],
                    "chunk_text": r["chunk_text"],
                    "similarity": float(r["similarity"]) if r["similarity"] is not None else 0.0,
                }
                for r in chunk_rows
            ]
        except Exception as e:
            return await _persist_error_and_return(
                email,
                session_id,
                user_row,
                f"Retrieval failed: {e}",
            )

    # 4) Build the LLM prompt.
    context_block = _format_context(retrieved) if retrieved else "(no relevant documents found)"
    chat_messages: list[dict] = [{"role": "system", "content": SYSTEM_PROMPT}]
    # history was DESC; reverse to chronological
    for h in reversed(history_rows):
        if h["role"] in ("user", "assistant"):
            chat_messages.append({"role": h["role"], "content": h["content"]})
    chat_messages.append(
        {
            "role": "user",
            "content": (
                f"<context>\n{context_block}\n</context>\n\n"
                f"User question: {body.content}"
            ),
        }
    )

    # 5) Run completion.
    try:
        content, meta = await chat_completion(chat_messages)
    except Exception as e:
        return await _persist_error_and_return(
            email,
            session_id,
            user_row,
            f"LLM call failed: {e}",
        )

    # 6) Persist assistant message + bump session updated_at.
    cited_chunk_ids = [r["chunk_id"] for r in retrieved]
    async with db.acquire(email) as conn:
        assistant_row = await conn.fetchrow(
            """
            INSERT INTO messages (
                session_id, user_email, role, content, model,
                prompt_tokens, completion_tokens, latency_ms, cited_chunk_ids
            )
            VALUES ($1, $2, 'assistant', $3, $4, $5, $6, $7, $8::uuid[])
            RETURNING message_id, role, content, created_at
            """,
            session_id,
            email,
            content or "(no response)",
            meta.get("model") or DEFAULT_CHAT_MODEL,
            meta.get("prompt_tokens"),
            meta.get("completion_tokens"),
            meta.get("latency_ms"),
            cited_chunk_ids,
        )
        await conn.execute(
            "UPDATE sessions SET updated_at = now() WHERE session_id = $1",
            session_id,
        )

    # 7) Auto-generate session title if this is the first user turn.
    new_title: str | None = None
    if (current_title or "").strip().lower() in {"", "new chat", "untitled"} and not history_rows:
        new_title = await _generate_title(body.content, content)
        if new_title:
            await db.execute(
                email,
                "UPDATE sessions SET title = $1 WHERE session_id = $2",
                new_title,
                session_id,
            )

    user_out = MessageOut(
        message_id=str(user_row["message_id"]),
        role=user_row["role"],
        content=user_row["content"],
        created_at=user_row["created_at"].isoformat(),
        cited_chunks=[],
    )
    assistant_out = MessageOut(
        message_id=str(assistant_row["message_id"]),
        role=assistant_row["role"],
        content=assistant_row["content"],
        created_at=assistant_row["created_at"].isoformat(),
        cited_chunks=[CitedChunkOut(**r) for r in retrieved],
    )
    return PostMessageResponse(messages=[user_out, assistant_out], session_title=new_title)


async def _generate_title(user_msg: str, assistant_reply: str) -> str | None:
    """Ask the LLM for a 3-6 word session title. Returns None on failure."""
    prompt = (
        "Generate a concise 3-6 word title for a chat session that starts with "
        "this exchange. Reply with only the title, no quotes, no punctuation at the end.\n\n"
        f"User: {user_msg[:500]}\n"
        f"Assistant: {assistant_reply[:500]}"
    )
    try:
        content, _ = await chat_completion(
            [{"role": "user", "content": prompt}],
            model=DEFAULT_CHAT_MODEL,
        )
        title = (content or "").strip().strip('"').strip("'")
        # Trim to one line, cap length
        title = title.split("\n")[0].strip()[:80]
        return title or None
    except Exception as e:
        print(f"[messages] auto-title failed: {e}")
        return None


def _format_context(chunks: list[dict]) -> str:
    """Render retrieved chunks for the system prompt."""
    parts = []
    for i, c in enumerate(chunks, start=1):
        parts.append(
            f"[{i}] (Source: {c['filename']}, similarity={c['similarity']:.3f})\n"
            f"{c['chunk_text']}"
        )
    return "\n\n".join(parts)


async def _persist_error_and_return(
    email: str,
    session_id: str,
    user_row,
    error_text: str,
) -> PostMessageResponse:
    """Write an assistant error message and return both rows."""
    async with db.acquire(email) as conn:
        assistant_row = await conn.fetchrow(
            """
            INSERT INTO messages (
                session_id, user_email, role, content, model
            )
            VALUES ($1, $2, 'assistant', $3, 'error')
            RETURNING message_id, role, content, created_at
            """,
            session_id,
            email,
            f"I hit an error while answering: {error_text}",
        )
        await conn.execute(
            "UPDATE sessions SET updated_at = now() WHERE session_id = $1",
            session_id,
        )
    return PostMessageResponse(
        messages=[
            MessageOut(
                message_id=str(user_row["message_id"]),
                role=user_row["role"],
                content=user_row["content"],
                created_at=user_row["created_at"].isoformat(),
            ),
            MessageOut(
                message_id=str(assistant_row["message_id"]),
                role=assistant_row["role"],
                content=assistant_row["content"],
                created_at=assistant_row["created_at"].isoformat(),
            ),
        ]
    )
