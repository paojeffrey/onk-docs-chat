"""ONEOK Docs Chat — FastAPI entry point.

Serves the React SPA out of frontend/dist and exposes /api/* JSON endpoints.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from server.auth import UserIdentityMiddleware
from server.db import db
from server.routes import documents, health, messages, sessions, usage

ROOT = Path(__file__).resolve().parent
FRONTEND_DIST = ROOT / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Lazy: don't crash on startup if Lakebase is unreachable.
    yield
    await db.close()


app = FastAPI(title="ONEOK Docs Chat", lifespan=lifespan)
app.add_middleware(UserIdentityMiddleware)

# All API routes live under /api
app.include_router(health.router, prefix="/api")
app.include_router(sessions.router, prefix="/api")
app.include_router(messages.router, prefix="/api")
app.include_router(documents.router, prefix="/api")
app.include_router(usage.router, prefix="/api")


# Static SPA mount + history fallback
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(FRONTEND_DIST / "index.html")

    @app.get("/{full_path:path}")
    async def spa_fallback(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"error": "not found"}, status_code=404)
        # Serve specific static files (logo, favicon, etc) when they exist
        candidate = FRONTEND_DIST / full_path
        if candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
else:

    @app.get("/")
    async def index_dev() -> dict:
        return {
            "status": "ok",
            "note": "frontend/dist not built. Run `cd frontend && npm run build`.",
        }
