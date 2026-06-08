"""Foundation Model API client (embeddings + chat) using aiohttp + SDK-minted OAuth.

We deliberately avoid the OpenAI SDK here so we keep dependencies tight and the
auth path explicit. Tokens come from the same Databricks SDK auth chain used
elsewhere in the app (service principal in-app, CLI profile locally).
"""
from __future__ import annotations

import os
import time
from typing import Optional

import aiohttp

from server.config import IS_DATABRICKS_APP, LOCAL_CLI_PROFILE

EMBEDDING_ENDPOINT = "databricks-bge-large-en"
# Beta Unity AI Gateway endpoint (separate from serving endpoints) — provides
# guardrails, rate limits, usage tracking, and routing across providers.
# Queried via /ai-gateway/mlflow/v1/chat/completions with the model name in the body.
DEFAULT_CHAT_MODEL = "onk_docs_chat_gateway"
AI_GATEWAY_BASE_PATH = "/ai-gateway/mlflow/v1"

# Cache the workspace token briefly so we don't re-mint on every request.
_TOKEN_CACHE: dict[str, float | str | None] = {"token": None, "minted_at": 0.0}
_TOKEN_TTL_SECONDS = 30 * 60  # mint a fresh one every 30 min


def _workspace_host() -> str:
    """Return the workspace base URL with https:// prefix.

    In Databricks Apps, DATABRICKS_HOST is just the hostname (no scheme) —
    that's the gotcha called out in the apps skill docs.
    """
    host = os.environ.get("DATABRICKS_HOST", "").strip()
    if host:
        if not host.startswith("http"):
            host = f"https://{host}"
        return host.rstrip("/")
    # Fall back to the SDK config (handles local profile case).
    try:
        from databricks.sdk import WorkspaceClient

        w = (
            WorkspaceClient(profile=LOCAL_CLI_PROFILE)
            if (not IS_DATABRICKS_APP and LOCAL_CLI_PROFILE)
            else WorkspaceClient()
        )
        return (w.config.host or "").rstrip("/")
    except Exception:
        return ""


def _mint_workspace_token() -> Optional[str]:
    """Mint an OAuth token suitable for /serving-endpoints calls.

    Note: this is the *workspace* auth token, NOT the Lakebase Postgres
    credential. They're separate auth paths.
    """
    try:
        from databricks.sdk import WorkspaceClient

        if IS_DATABRICKS_APP:
            w = WorkspaceClient()
        else:
            w = (
                WorkspaceClient(profile=LOCAL_CLI_PROFILE)
                if LOCAL_CLI_PROFILE
                else WorkspaceClient()
            )
        # Prefer direct token if available; otherwise extract from authenticate().
        if getattr(w.config, "token", None):
            return w.config.token  # type: ignore[return-value]
        headers = w.config.authenticate()
        if headers and "Authorization" in headers:
            return headers["Authorization"].replace("Bearer ", "")
    except Exception as e:
        print(f"[llm] token mint failed: {e}")
    return None


def _get_token() -> Optional[str]:
    age = time.time() - float(_TOKEN_CACHE["minted_at"] or 0.0)
    if _TOKEN_CACHE["token"] and age < _TOKEN_TTL_SECONDS:
        return _TOKEN_CACHE["token"]  # type: ignore[return-value]
    token = _mint_workspace_token()
    if token:
        _TOKEN_CACHE["token"] = token
        _TOKEN_CACHE["minted_at"] = time.time()
    return token


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Embed a batch of texts with databricks-bge-large-en-v1.5 (1024 dims).

    Returns a list of vectors in the same order as the input texts.
    """
    if not texts:
        return []
    host = _workspace_host()
    token = _get_token()
    if not host or not token:
        raise RuntimeError(
            "Cannot reach Foundation Model API: missing host or token. "
            "Check DATABRICKS_HOST and SDK auth."
        )
    url = f"{host}/serving-endpoints/{EMBEDDING_ENDPOINT}/invocations"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {"input": texts}
    timeout = aiohttp.ClientTimeout(total=120)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise RuntimeError(f"embed_texts {resp.status}: {body[:500]}")
            data = await resp.json()
    # OpenAI-style envelope: {"data": [{"embedding": [...]}], "model": ...}
    items = data.get("data") or []
    vectors = [item.get("embedding") for item in items]
    if len(vectors) != len(texts):
        raise RuntimeError(
            f"embedding count mismatch: got {len(vectors)} for {len(texts)} inputs"
        )
    return vectors


async def chat_completion(
    messages: list[dict],
    model: str = DEFAULT_CHAT_MODEL,
    max_tokens: int = 1024,
    temperature: float = 0.2,
) -> tuple[str, dict]:
    """Run a chat completion against a Databricks serving endpoint.

    Returns (content, metadata) where metadata contains model, prompt_tokens,
    completion_tokens, and latency_ms.
    """
    host = _workspace_host()
    token = _get_token()
    if not host or not token:
        raise RuntimeError(
            "Cannot reach Foundation Model API: missing host or token. "
            "Check DATABRICKS_HOST and SDK auth."
        )
    # Beta Unity AI Gateway uses an OpenAI-style URL + model name in body
    # (not the legacy /serving-endpoints/{name}/invocations shape).
    url = f"{host}{AI_GATEWAY_BASE_PATH}/chat/completions"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    timeout = aiohttp.ClientTimeout(total=120)
    started = time.time()
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(url, json=payload, headers=headers) as resp:
            if resp.status != 200:
                body = await resp.text()
                raise RuntimeError(f"chat_completion {resp.status}: {body[:500]}")
            data = await resp.json()
    latency_ms = int((time.time() - started) * 1000)
    # OpenAI-compatible envelope
    choices = data.get("choices") or []
    content = ""
    if choices:
        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
    usage = data.get("usage") or {}
    metadata = {
        "model": data.get("model") or model,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "latency_ms": latency_ms,
    }
    return content, metadata
