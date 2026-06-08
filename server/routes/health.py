import base64
import json
import os
from fastapi import APIRouter, Depends

from server.auth import current_user
from server.config import IS_DATABRICKS_APP, LAKEBASE_ENDPOINT_PATH, get_last_mint_error, get_lakebase_token, pg_settings
from server.db import db

router = APIRouter()


def _decode_jwt_payload(jwt_token: str) -> dict:
    try:
        payload_b64 = jwt_token.split(".")[1]
        payload_b64 += "=" * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(payload_b64))
    except Exception as e:
        return {"_decode_error": f"{type(e).__name__}: {e}"}


@router.get("/diag/token")
async def diag_token(email: str = Depends(current_user)) -> dict:
    """Mint a fresh token and decode its sub/scope. Helps debug PG role mismatch."""
    token = get_lakebase_token()
    if not token:
        return {"ok": False, "mint_error": get_last_mint_error()}
    claims = _decode_jwt_payload(token)
    return {
        "ok": True,
        "token_len": len(token),
        "sub": claims.get("sub"),
        "client_id": claims.get("client_id"),
        "aud": claims.get("aud"),
        "scope": claims.get("scope"),
        "iss": claims.get("iss"),
    }


@router.get("/health")
async def health() -> dict:
    """Liveness probe. Reports whether the Lakebase pool is up."""
    pool_ok = False
    pool_error: str | None = None
    try:
        pool = await db.get_pool()
        if pool is not None:
            async with pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
                pool_ok = True
    except Exception as e:
        pool_error = f"{type(e).__name__}: {e}"
    s = pg_settings()
    return {
        "status": "healthy",
        "lakebase_connected": pool_ok,
        "demo_mode": db.demo_mode,
        "lakebase_error": pool_error,
        "mint_error": get_last_mint_error(),
        "pool_error": db.last_pool_error,
        "token_len": db.last_token_len,
        "is_databricks_app": IS_DATABRICKS_APP,
        "endpoint_path": LAKEBASE_ENDPOINT_PATH,
        "pg_user": s.user,
        "pg_database": s.database,
        "databricks_host": os.environ.get("DATABRICKS_HOST"),
        "has_client_id": bool(os.environ.get("DATABRICKS_CLIENT_ID")),
        "has_client_secret": bool(os.environ.get("DATABRICKS_CLIENT_SECRET")),
    }


@router.get("/me")
async def me(email: str = Depends(current_user)) -> dict:
    return {"email": email}
