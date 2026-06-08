export type Session = {
  session_id: string;
  title: string | null;
  created_at: string;
  updated_at: string;
};

export type CitedChunk = {
  chunk_id: string;
  doc_id: string;
  filename: string;
  chunk_text: string;
  similarity: number;
};

export type Message = {
  message_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  cited_chunks?: CitedChunk[];
};

export type DocumentMeta = {
  doc_id: string;
  filename: string;
  content_type: string | null;
  size_bytes: number | null;
  uploaded_at: string;
  chunk_count?: number;
};

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  me: () => fetch("/api/me").then(json<{ email: string }>),
  health: () => fetch("/api/health").then(json<any>),

  listSessions: () => fetch("/api/sessions").then(json<Session[]>),
  createSession: (title?: string) =>
    fetch("/api/sessions", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ title }),
    }).then(json<Session>),
  deleteSession: (id: string) =>
    fetch(`/api/sessions/${id}`, { method: "DELETE" }).then(json<any>),

  listMessages: (sessionId: string) =>
    fetch(`/api/sessions/${sessionId}/messages`).then(json<Message[]>),
  sendMessage: (sessionId: string, content: string) =>
    fetch(`/api/sessions/${sessionId}/messages`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ content }),
    }).then(json<Message[]>),

  listDocuments: () => fetch("/api/documents").then(json<DocumentMeta[]>),
  uploadDocument: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch("/api/documents", { method: "POST", body: fd }).then(
      json<DocumentMeta>
    );
  },
};
