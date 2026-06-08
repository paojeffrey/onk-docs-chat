"""FastAPI middleware: extract user identity from X-Forwarded-Email or local fallback."""
from __future__ import annotations

import os

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from server.config import LOCAL_DEV_USER


class UserIdentityMiddleware(BaseHTTPMiddleware):
    """Stash the authenticated user email on `request.state.user_email`.

    Databricks Apps injects `X-Forwarded-Email` from the OAuth proxy.
    Local dev falls back to env var `LOCAL_DEV_USER`.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        email = request.headers.get("x-forwarded-email")
        if not email:
            email = os.environ.get("LOCAL_DEV_USER", LOCAL_DEV_USER)
        request.state.user_email = email
        return await call_next(request)


def current_user(request: Request) -> str:
    """FastAPI dependency to pull the user email off request.state."""
    email = getattr(request.state, "user_email", None)
    if not email:
        email = os.environ.get("LOCAL_DEV_USER", LOCAL_DEV_USER)
    return email
