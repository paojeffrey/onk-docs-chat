-- ONEOK Docs Chat — Lakebase schema bootstrap
-- Run once against the `chatapp` database (NOT the default `postgres` database).
-- The default `postgres.public` schema is restricted on Lakebase autoscaling.

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS sessions (
  session_id   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_email   TEXT NOT NULL,
  title        TEXT,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  archived     BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_email, updated_at DESC);

CREATE TABLE IF NOT EXISTS documents (
  doc_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_email    TEXT NOT NULL,
  filename      TEXT NOT NULL,
  content_type  TEXT,
  size_bytes    BIGINT,
  raw_bytes     BYTEA,
  storage_uri   TEXT,
  parsed_text   TEXT,
  uploaded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  deleted       BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS idx_documents_user ON documents(user_email);

CREATE TABLE IF NOT EXISTS document_chunks (
  chunk_id     UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  doc_id       UUID NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  user_email   TEXT NOT NULL,
  chunk_index  INT  NOT NULL,
  chunk_text   TEXT NOT NULL,
  embedding    VECTOR(1024),
  UNIQUE (doc_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_chunks_user ON document_chunks(user_email);
CREATE INDEX IF NOT EXISTS idx_chunks_hnsw ON document_chunks USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS session_documents (
  session_id   UUID NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  doc_id       UUID NOT NULL REFERENCES documents(doc_id) ON DELETE CASCADE,
  user_email   TEXT NOT NULL,
  attached_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (session_id, doc_id)
);

CREATE TABLE IF NOT EXISTS messages (
  message_id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  session_id        UUID NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
  user_email        TEXT NOT NULL,
  role              TEXT NOT NULL CHECK (role IN ('user','assistant','system')),
  content           TEXT NOT NULL,
  cited_chunk_ids   UUID[],
  model             TEXT,
  prompt_tokens     INT,
  completion_tokens INT,
  latency_ms        INT,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

ALTER TABLE sessions          ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents         ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks   ENABLE ROW LEVEL SECURITY;
ALTER TABLE session_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE messages          ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS user_iso ON sessions;
CREATE POLICY user_iso ON sessions USING (user_email = current_setting('app.current_user', true));
DROP POLICY IF EXISTS user_iso ON documents;
CREATE POLICY user_iso ON documents USING (user_email = current_setting('app.current_user', true));
DROP POLICY IF EXISTS user_iso ON document_chunks;
CREATE POLICY user_iso ON document_chunks USING (user_email = current_setting('app.current_user', true));
DROP POLICY IF EXISTS user_iso ON session_documents;
CREATE POLICY user_iso ON session_documents USING (user_email = current_setting('app.current_user', true));
DROP POLICY IF EXISTS user_iso ON messages;
CREATE POLICY user_iso ON messages USING (user_email = current_setting('app.current_user', true));
