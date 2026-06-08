"""One-shot Lakebase bootstrap.

Usage:
    # First time (creates the `chatapp` database in the default postgres DB):
    uv run python bootstrap.py --create-db

    # Then apply schema + RLS to chatapp:
    uv run python bootstrap.py

`postgres.public` on Lakebase autoscaling is locked down; we create our own
database `chatapp` and put everything there.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

import asyncpg

from server.config import LAKEBASE_HOST_DEFAULT, LOCAL_DEV_USER, get_lakebase_token

ROOT = Path(__file__).resolve().parent
SCHEMA_SQL = (ROOT / "bootstrap.sql").read_text()
TARGET_DB = "chatapp"


async def _connect(database: str) -> asyncpg.Connection:
    token = get_lakebase_token()
    if not token:
        print("Could not mint a Lakebase OAuth credential. "
              "Check `databricks auth profiles` and pass -p jpao.")
        sys.exit(1)
    return await asyncpg.connect(
        host=LAKEBASE_HOST_DEFAULT,
        port=5432,
        database=database,
        user=LOCAL_DEV_USER,
        password=token,
        ssl="require",
    )


async def create_db() -> None:
    conn = await _connect("postgres")
    try:
        exists = await conn.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", TARGET_DB
        )
        if exists:
            print(f"database {TARGET_DB} already exists; skipping CREATE DATABASE")
            return
        # CREATE DATABASE can't run inside a transaction
        await conn.execute(f'CREATE DATABASE "{TARGET_DB}"')
        print(f"created database {TARGET_DB}")
    finally:
        await conn.close()


async def apply_schema() -> None:
    conn = await _connect(TARGET_DB)
    try:
        await conn.execute(SCHEMA_SQL)
        print("schema applied successfully")
        # Sanity check
        tables = await conn.fetch(
            """
            SELECT tablename FROM pg_tables
            WHERE schemaname = 'public'
            ORDER BY tablename
            """
        )
        print("tables present:")
        for t in tables:
            print(f"  - {t['tablename']}")
    finally:
        await conn.close()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--create-db", action="store_true",
                        help=f"CREATE DATABASE {TARGET_DB} before applying schema")
    args = parser.parse_args()

    if args.create_db:
        await create_db()
    await apply_schema()


if __name__ == "__main__":
    asyncio.run(main())
