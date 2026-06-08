"""Dual-mode config: local profile `jpao` vs in-app service principal."""
from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Optional


IS_DATABRICKS_APP = bool(os.environ.get("DATABRICKS_APP_NAME"))
LOCAL_DEV_USER = os.environ.get("LOCAL_DEV_USER", "jeffrey.pao@databricks.com")
LOCAL_CLI_PROFILE = os.environ.get("DATABRICKS_PROFILE", "jpao")

# Lakebase wiring (autoscaling tier — no UI-attached resource yet at scaffold time)
LAKEBASE_ENDPOINT_PATH = os.environ.get(
    "LAKEBASE_ENDPOINT_PATH",
    "projects/onk-docs-chat/branches/production/endpoints/primary",
)
LAKEBASE_HOST_DEFAULT = "ep-dawn-butterfly-d2ax42l4.database.us-east-1.cloud.databricks.com"
LAKEBASE_DB_DEFAULT = "chatapp"


@dataclass
class PgSettings:
    host: str
    port: int
    database: str
    user: str


def pg_settings() -> PgSettings:
    """Resolve Postgres connection parameters.

    Static env vars from app.yaml provide host/port/database. PGUSER is:
    - in-app: the service principal client_id (DATABRICKS_CLIENT_ID)
    - locally: the developer's email (LOCAL_DEV_USER)
    """
    host = os.environ.get("PGHOST") or LAKEBASE_HOST_DEFAULT
    port = int(os.environ.get("PGPORT") or 5432)
    database = os.environ.get("PGDATABASE") or LAKEBASE_DB_DEFAULT
    user = (
        os.environ.get("PGUSER")
        or (os.environ.get("DATABRICKS_CLIENT_ID") if IS_DATABRICKS_APP else None)
        or LOCAL_DEV_USER
    )
    return PgSettings(host=host, port=port, database=database, user=user)


def _mint_via_sdk() -> Optional[str]:
    """Mint a Lakebase autoscaling credential via the Databricks SDK.

    Used in-app where the CLI binary isn't on PATH but the service principal
    auth env vars are auto-injected.
    """
    global LAST_MINT_ERROR
    try:
        from databricks.sdk import WorkspaceClient
        import requests

        w = WorkspaceClient()
        host = (w.config.host or "").rstrip("/")
        if host and not host.startswith("http"):
            host = f"https://{host}"
        headers = w.config.authenticate()
        url = f"{host}/api/2.0/postgres/credentials"
        r = requests.post(
            url,
            headers={**headers, "Content-Type": "application/json"},
            json={"endpoint": LAKEBASE_ENDPOINT_PATH},
            timeout=20,
        )
        if r.ok:
            return r.json().get("token")
        msg = f"mint HTTP {r.status_code} on {url}: {r.text[:400]}"
        print(f"[lakebase] {msg}")
        LAST_MINT_ERROR = msg
        return None
    except Exception as e:
        msg = f"SDK mint exception: {type(e).__name__}: {e}"
        print(f"[lakebase] {msg}")
        LAST_MINT_ERROR = msg
        return None


def _mint_via_cli() -> Optional[str]:
    """Mint a credential via the local `databricks` CLI (dev mode)."""
    cmd = [
        "databricks",
        "postgres",
        "generate-database-credential",
        LAKEBASE_ENDPOINT_PATH,
        "-o",
        "json",
    ]
    if LOCAL_CLI_PROFILE:
        cmd.extend(["-p", LOCAL_CLI_PROFILE])
    try:
        result = subprocess.run(
            cmd, check=True, capture_output=True, text=True, timeout=30
        )
        import json as _json
        return _json.loads(result.stdout).get("token")
    except subprocess.CalledProcessError as e:
        print(f"[lakebase] CLI mint failed: {e.stderr}")
        return None
    except FileNotFoundError:
        return None
    except Exception as e:
        print(f"[lakebase] CLI mint error: {e}")
        return None


LAST_MINT_ERROR: Optional[str] = None


def get_last_mint_error() -> Optional[str]:
    return LAST_MINT_ERROR


def get_lakebase_token() -> Optional[str]:
    """Mint a short-lived OAuth credential for Lakebase autoscaling Postgres.

    Token TTL ~1h. Callers should refresh well before expiry.
    In Databricks Apps we go through the SDK (no CLI binary on PATH); locally
    we shell out to the CLI with the configured profile.
    """
    global LAST_MINT_ERROR
    LAST_MINT_ERROR = None
    if IS_DATABRICKS_APP:
        token = _mint_via_sdk()
        if token:
            return token
    token = _mint_via_cli()
    if token:
        return token
    if not IS_DATABRICKS_APP:
        token = _mint_via_sdk()
    if not token and LAST_MINT_ERROR is None:
        LAST_MINT_ERROR = "all mint paths returned None"
    return token
