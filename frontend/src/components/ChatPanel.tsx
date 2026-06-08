import { useEffect, useMemo, useRef, useState } from "react";
import { Send, Paperclip, FileText } from "lucide-react";
import { useChat } from "../store/chat";
import type { CitedChunk, Message } from "../lib/api";

function MessageRow({ message }: { message: Message }) {
  const [expanded, setExpanded] = useState<string | null>(null);
  const isUser = message.role === "user";

  // Group cited chunks by doc so we list each source once.
  const sources = useMemo(() => {
    const cited = message.cited_chunks || [];
    const byDoc = new Map<
      string,
      { doc_id: string; filename: string; chunks: CitedChunk[] }
    >();
    for (const c of cited) {
      const entry = byDoc.get(c.doc_id) || {
        doc_id: c.doc_id,
        filename: c.filename,
        chunks: [],
      };
      entry.chunks.push(c);
      byDoc.set(c.doc_id, entry);
    }
    return Array.from(byDoc.values());
  }, [message]);

  return (
    <div className={`flex ${isUser ? "justify-end" : "justify-start"}`}>
      <div
        className={`max-w-[75%] rounded-lg px-4 py-2.5 text-sm shadow-sm ${
          isUser
            ? "bg-oneok text-white whitespace-pre-wrap"
            : "bg-white text-slate-800 border border-slate-200"
        }`}
      >
        <div className="whitespace-pre-wrap">{message.content}</div>
        {!isUser && sources.length > 0 && (
          <div className="mt-3 border-t border-slate-200 pt-2">
            <div className="text-xs uppercase tracking-wider text-slate-400 mb-1">
              Sources
            </div>
            <div className="flex flex-wrap gap-1.5">
              {sources.map((s) => (
                <button
                  key={s.doc_id}
                  type="button"
                  onClick={() =>
                    setExpanded(expanded === s.doc_id ? null : s.doc_id)
                  }
                  className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700"
                  title={s.filename}
                >
                  <FileText className="h-3 w-3" />
                  <span className="max-w-[180px] truncate">{s.filename}</span>
                </button>
              ))}
            </div>
            {expanded && (
              <div className="mt-2 space-y-2">
                {sources
                  .find((s) => s.doc_id === expanded)
                  ?.chunks.map((c) => (
                    <div
                      key={c.chunk_id}
                      className="text-xs bg-slate-50 border border-slate-200 rounded p-2 text-slate-700 whitespace-pre-wrap"
                    >
                      {c.chunk_text}
                    </div>
                  ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export function ChatPanel() {
  const currentSessionId = useChat((s) => s.currentSessionId);
  const messages = useChat((s) => s.messages);
  const sending = useChat((s) => s.sending);
  const send = useChat((s) => s.sendMessage);
  const documents = useChat((s) => s.documents);
  const upload = useChat((s) => s.uploadDocument);

  const [text, setText] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  if (!currentSessionId) {
    return (
      <div className="flex-1 flex items-center justify-center text-center px-8">
        <div className="max-w-md">
          <h2 className="text-xl font-semibold text-slate-700 mb-2">
            Select a chat or start a new one.
          </h2>
          <p className="text-sm text-slate-500">
            Your chat history and uploaded documents are stored privately in
            Lakebase, scoped to your account via Postgres row-level security.
          </p>
        </div>
      </div>
    );
  }

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!text.trim() || sending) return;
    const t = text;
    setText("");
    await send(t);
  };

  const handleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    await upload(f);
    if (fileRef.current) fileRef.current.value = "";
  };

  return (
    <div className="flex-1 flex flex-col bg-slate-50">
      {documents.length > 0 && (
        <div className="border-b border-slate-200 bg-white px-6 py-2 flex items-center gap-3 overflow-x-auto">
          <span className="text-xs text-slate-500 shrink-0">Library:</span>
          {documents.map((d) => (
            <div
              key={d.doc_id}
              className="flex items-center gap-1.5 text-xs bg-slate-100 text-slate-700 px-2 py-1 rounded shrink-0"
              title={d.filename}
            >
              <FileText className="h-3 w-3" />
              <span className="max-w-[160px] truncate">{d.filename}</span>
            </div>
          ))}
        </div>
      )}

      <div className="flex-1 overflow-y-auto px-6 py-6">
        <div className="max-w-3xl mx-auto space-y-4">
          {messages.length === 0 && (
            <p className="text-center text-sm text-slate-400 py-12">
              No messages yet. Ask a question to get started.
            </p>
          )}
          {messages.map((m) => (
            <MessageRow key={m.message_id} message={m} />
          ))}
          <div ref={bottomRef} />
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        className="border-t border-slate-200 bg-white px-6 py-4"
      >
        <div className="max-w-3xl mx-auto flex items-end gap-2">
          <input
            ref={fileRef}
            type="file"
            className="hidden"
            onChange={handleFile}
            accept="*/*"
          />
          <button
            type="button"
            onClick={() => fileRef.current?.click()}
            className="h-11 w-11 shrink-0 flex items-center justify-center rounded-md text-slate-500 hover:bg-slate-100"
            title="Attach a document"
          >
            <Paperclip className="h-5 w-5" />
          </button>
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                handleSubmit(e as any);
              }
            }}
            rows={1}
            placeholder="Ask a question about your documents..."
            className="flex-1 resize-none rounded-md border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-oneok"
          />
          <button
            type="submit"
            disabled={sending || !text.trim()}
            className="h-11 px-4 shrink-0 flex items-center gap-2 rounded-md bg-oneok text-white font-medium text-sm hover:bg-oneok-dark disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Send className="h-4 w-4" />
            Send
          </button>
        </div>
      </form>
    </div>
  );
}
