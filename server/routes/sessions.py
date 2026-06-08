from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.auth import current_user
from server.db import db

router = APIRouter(prefix="/sessions")


class SessionCreate(BaseModel):
    title: str | None = None


class SessionUpdate(BaseModel):
    title: str


class SessionOut(BaseModel):
    session_id: str
    title: str | None
    created_at: str
    updated_at: str


@router.get("", response_model=list[SessionOut])
async def list_sessions(email: str = Depends(current_user)) -> list[SessionOut]:
    rows = await db.fetch(
        email,
        """
        SELECT session_id, title, created_at, updated_at
        FROM sessions
        WHERE archived = FALSE
        ORDER BY updated_at DESC
        """,
    )
    return [
        SessionOut(
            session_id=str(r["session_id"]),
            title=r["title"],
            created_at=r["created_at"].isoformat(),
            updated_at=r["updated_at"].isoformat(),
        )
        for r in rows
    ]


@router.post("", response_model=SessionOut)
async def create_session(
    body: SessionCreate, email: str = Depends(current_user)
) -> SessionOut:
    title = body.title or "New chat"
    row = await db.fetchrow(
        email,
        """
        INSERT INTO sessions (user_email, title)
        VALUES ($1, $2)
        RETURNING session_id, title, created_at, updated_at
        """,
        email,
        title,
    )
    if row is None:
        raise HTTPException(status_code=500, detail="failed to create session")
    return SessionOut(
        session_id=str(row["session_id"]),
        title=row["title"],
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


@router.patch("/{session_id}", response_model=SessionOut)
async def update_session(
    session_id: str, body: SessionUpdate, email: str = Depends(current_user)
) -> SessionOut:
    title = (body.title or "").strip() or "Untitled"
    row = await db.fetchrow(
        email,
        """
        UPDATE sessions SET title = $1, updated_at = now()
        WHERE session_id = $2
        RETURNING session_id, title, created_at, updated_at
        """,
        title,
        session_id,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="session not found")
    return SessionOut(
        session_id=str(row["session_id"]),
        title=row["title"],
        created_at=row["created_at"].isoformat(),
        updated_at=row["updated_at"].isoformat(),
    )


@router.delete("/{session_id}")
async def delete_session(session_id: str, email: str = Depends(current_user)) -> dict:
    # Soft delete — preserves history and any attached documents
    result = await db.execute(
        email,
        "UPDATE sessions SET archived = TRUE, updated_at = now() WHERE session_id = $1",
        session_id,
    )
    # result like 'UPDATE 1' or 'UPDATE 0' — the RLS policy enforces tenant scope
    return {"ok": True, "result": result}
