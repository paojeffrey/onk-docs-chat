"""Async Lakebase Postgres pool with OAuth token refresh and per-request RLS context."""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

import asyncpg

from server.config import get_lakebase_token, pg_settings

# Tokens are short-lived (~1h). Refresh on a generous margin.
TOKEN_REFRESH_SECONDS = 45 * 60


class LakebasePool:
    """Holds a single asyncpg.Pool keyed on a freshly-minted OAuth token.

    When the token expires we close the pool and rebuild it lazily on next use.
    """

    def __init__(self) -> None:
        self._pool: Optional[asyncpg.Pool] = None
        self._token_minted_at: float = 0.0
        self._lock = asyncio.Lock()
        self._demo_mode = False
        self._last_pool_error: Optional[str] = None
        self._last_token_seen_len: int = 0

    @property
    def demo_mode(self) -> bool:
        return self._demo_mode

    @property
    def last_pool_error(self) -> Optional[str]:
        return self._last_pool_error

    @property
    def last_token_len(self) -> int:
        return self._last_token_seen_len

    async def _build_pool(self) -> Optional[asyncpg.Pool]:
        token = get_lakebase_token()
        if not token:
            self._demo_mode = True
            self._last_token_seen_len = 0
            self._last_pool_error = "token mint returned None"
            return None
        self._last_token_seen_len = len(token)
        s = pg_settings()
        try:
            pool = await asyncpg.create_pool(
                host=s.host,
                port=s.port,
                database=s.database,
                user=s.user,
                password=token,
                ssl="require",
                min_size=1,
                max_size=8,
                command_timeout=30,
            )
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            print(f"[db] pool creation failed: {msg}")
            self._last_pool_error = msg
            self._demo_mode = True
            return None
        self._demo_mode = False
        self._last_pool_error = None
        self._token_minted_at = time.time()
        return pool

    async def get_pool(self) -> Optional[asyncpg.Pool]:
        async with self._lock:
            age = time.time() - self._token_minted_at
            if self._pool is None or age > TOKEN_REFRESH_SECONDS:
                if self._pool is not None:
                    try:
                        await self._pool.close()
                    except Exception:
                        pass
                    self._pool = None
                self._pool = await self._build_pool()
            return self._pool

    async def close(self) -> None:
        async with self._lock:
            if self._pool is not None:
                try:
                    await self._pool.close()
                finally:
                    self._pool = None

    @asynccontextmanager
    async def acquire(self, user_email: str) -> AsyncIterator[asyncpg.Connection]:
        """Acquire a connection inside a transaction with RLS context set.

        Every transaction begins by setting `app.current_user` so the
        `user_iso` row-level-security policies on every table can filter rows.
        """
        pool = await self.get_pool()
        if pool is None:
            raise RuntimeError(
                "Lakebase unavailable. Did you mint a credential? "
                "Try: databricks postgres generate-database-credential ... -p jpao"
            )
        async with pool.acquire() as conn:
            async with conn.transaction():
                # set_config(name, value, is_local=true) — scoped to this txn
                await conn.execute(
                    "SELECT set_config('app.current_user', $1, true)",
                    user_email,
                )
                yield conn

    async def fetch(self, user_email: str, sql: str, *args: Any) -> list[asyncpg.Record]:
        async with self.acquire(user_email) as conn:
            return await conn.fetch(sql, *args)

    async def fetchrow(self, user_email: str, sql: str, *args: Any) -> Optional[asyncpg.Record]:
        async with self.acquire(user_email) as conn:
            return await conn.fetchrow(sql, *args)

    async def execute(self, user_email: str, sql: str, *args: Any) -> str:
        async with self.acquire(user_email) as conn:
            return await conn.execute(sql, *args)


db = LakebasePool()
