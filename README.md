# ONEOK Document Assistant

Stateful "chat with your documents" demo on Databricks Apps + Lakebase (autoscaling Postgres) with per-user row-level security.

This is a **scaffold**: chat history, sessions, document metadata, and RLS isolation all work end-to-end. LLM responses are stubbed (`[LLM response will appear here]`) and PDF parsing is stubbed (`[PDF parsing not yet implemented]`). The next milestones are wiring up Foundation Model API, real chunking + embeddings, and vector search.

## Architecture

- **Frontend:** React + Vite + TypeScript + Tailwind, Zustand state
- **Backend:** FastAPI + asyncpg, Lakebase autoscaling Postgres
- **Auth:** `X-Forwarded-Email` header in Databricks Apps; `LOCAL_DEV_USER` env var locally
- **Tenant isolation:** Postgres RLS — every transaction runs `SET LOCAL app.current_user = <email>` before any query

## One-time bootstrap

```bash
# 1. Create the `chatapp` database (postgres.public is restricted on Lakebase autoscaling)
uv run python bootstrap.py --create-db

# 2. Apply schema + RLS policies
uv run python bootstrap.py
```

## Local dev

```bash
# Backend
uv sync
LOCAL_DEV_USER=jeffrey.pao@databricks.com uv run uvicorn app:app --reload --port 8000

# Frontend (in another shell)
cd frontend && npm install && npm run dev
# -> http://localhost:5173 (Vite proxies /api to :8000)
```

## Deploy

```bash
# Build the SPA
cd frontend && npm install && npm run build && cd ..

# Sync source to workspace (one-shot)
databricks sync . /Workspace/Users/jeffrey.pao@databricks.com/onk-docs-chat \
  --exclude node_modules --exclude .venv --exclude __pycache__ \
  --exclude .git --exclude "frontend/src" --exclude "frontend/public" \
  -p jpao

# First time only — create the app
databricks apps create onk-docs-chat \
  --description "ONEOK chat with your documents" -p jpao

# Deploy
databricks apps deploy onk-docs-chat \
  --source-code-path /Workspace/Users/jeffrey.pao@databricks.com/onk-docs-chat \
  -p jpao
```

After deploy, attach the Lakebase database `projects/onk-docs-chat` to the app as a resource named `database` so `PGHOST/PGPORT/PGDATABASE/PGUSER` get injected.

## What's working / what's stubbed

| Area | Status |
|---|---|
| Auth (X-Forwarded-Email + local fallback) | working |
| Session CRUD | working |
| Message append (user) | working |
| Assistant reply | **stubbed** |
| Document upload (metadata only) | working |
| PDF/text parsing | **stubbed** |
| Chunking + embeddings | not yet |
| Vector search | not yet (schema + HNSW index ready) |
| RLS isolation per user | working |
| Lakebase OAuth token refresh | working (45-min refresh) |
