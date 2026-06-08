"""Per-user token usage tracking + 1M-token quota enforcement."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from server.auth import current_user
from server.db import db

router = APIRouter()

TOKEN_LIMIT = 1_000_000


class UsageOut(BaseModel):
    used: int
    limit: int
    remaining: int
    percent_used: float
    over_limit: bool


async def get_user_usage(email: str) -> UsageOut:
    """Sum prompt + completion tokens across all of the user's messages."""
    row = await db.fetchrow(
        email,
        """
        SELECT COALESCE(SUM(COALESCE(prompt_tokens, 0)
                          + COALESCE(completion_tokens, 0)), 0) AS used
        FROM messages
        WHERE role = 'assistant'
        """,
    )
    used = int(row["used"] if row else 0)
    remaining = max(0, TOKEN_LIMIT - used)
    return UsageOut(
        used=used,
        limit=TOKEN_LIMIT,
        remaining=remaining,
        percent_used=round(100.0 * used / TOKEN_LIMIT, 2),
        over_limit=used >= TOKEN_LIMIT,
    )


async def require_under_limit(email: str) -> None:
    """Raise 429 if user has exhausted their 1M-token quota."""
    usage = await get_user_usage(email)
    if usage.over_limit:
        raise HTTPException(
            status_code=429,
            detail=(
                f"Token quota exceeded: {usage.used:,} / {usage.limit:,} tokens used. "
                "Contact your administrator to increase your quota."
            ),
        )


@router.get("/usage", response_model=UsageOut)
async def usage(email: str = Depends(current_user)) -> UsageOut:
    return await get_user_usage(email)
