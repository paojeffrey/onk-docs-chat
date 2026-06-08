// ONEOK Document Assistant — self-contained bundle.
// React + ReactDOM loaded as UMD globals from /assets/vendor/. No external CDN
// (esm.sh, jsdelivr, etc.) so the page works regardless of upstream module CDNs.
// The mirrored Vite source tree under frontend/src is the canonical version
// for future bundled builds.

const React = window.React;
const ReactDOM = window.ReactDOM;
const { useEffect, useRef, useState, useSyncExternalStore } = React;
const createRoot = ReactDOM.createRoot;

const h = React.createElement;

// Minimal zustand-compatible store: create((set, get) => ({...})) returns a
// hook that takes a selector and re-renders on changes.
function create(initializer) {
  let state;
  const listeners = new Set();
  const setState = (partial) => {
    const next = typeof partial === "function" ? partial(state) : partial;
    state = { ...state, ...next };
    listeners.forEach((l) => l());
  };
  const getState = () => state;
  const subscribe = (l) => { listeners.add(l); return () => listeners.delete(l); };
  state = initializer(setState, getState);
  return function useStore(selector) {
    return useSyncExternalStore(subscribe, () => selector(state), () => selector(state));
  };
}

// ---------- API ----------
async function jsonReq(res) {
  if (!res.ok) {
    const txt = await res.text();
    throw new Error(`${res.status}: ${txt}`);
  }
  return res.json();
}
const api = {
  me: () => fetch("/api/me").then(jsonReq),
  listSessions: () => fetch("/api/sessions").then(jsonReq),
  createSession: (title) =>
    fetch("/api/sessions", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ title }),
    }).then(jsonReq),
  deleteSession: (id) =>
    fetch(`/api/sessions/${id}`, { method: "DELETE" }).then(jsonReq),
  renameSession: (id, title) =>
    fetch(`/api/sessions/${id}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ title }),
    }).then(jsonReq),
  listMessages: (sid) => fetch(`/api/sessions/${sid}/messages`).then(jsonReq),
  sendMessage: (sid, content) =>
    fetch(`/api/sessions/${sid}/messages`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ content }),
    }).then(jsonReq),
  getUsage: () => fetch("/api/usage").then(jsonReq),
  listDocuments: () => fetch("/api/documents").then(jsonReq),
  uploadDocument: (file, sessionId) => {
    const fd = new FormData();
    fd.append("file", file);
    if (sessionId) fd.append("session_id", sessionId);
    return fetch("/api/documents", { method: "POST", body: fd }).then(jsonReq);
  },
};

// ---------- Store ----------
const useChat = create((set, get) => ({
  email: null,
  sessions: [],
  currentSessionId: null,
  messages: [],
  documents: [],
  usage: null,         // { used, limit, remaining, percent_used, over_limit }
  sending: false,
  error: null,

  loadMe: async () => {
    try { set({ email: (await api.me()).email }); }
    catch (e) { set({ error: e.message }); }
  },
  loadUsage: async () => {
    try { set({ usage: await api.getUsage() }); }
    catch (e) { /* non-fatal — keep last known */ }
  },
  loadSessions: async () => {
    try { set({ sessions: await api.listSessions(), error: null }); }
    catch (e) { set({ error: e.message }); }
  },
  loadDocuments: async () => {
    try { set({ documents: await api.listDocuments() }); }
    catch (e) { set({ error: e.message }); }
  },
  selectSession: async (id) => {
    set({ currentSessionId: id, messages: [] });
    try { set({ messages: await api.listMessages(id) }); }
    catch (e) { set({ error: e.message }); }
  },
  newSession: async () => {
    try {
      const s = await api.createSession();
      set((st) => ({
        sessions: [s, ...st.sessions],
        currentSessionId: s.session_id,
        messages: [],
      }));
    } catch (e) { set({ error: e.message }); }
  },
  deleteSession: async (id) => {
    try {
      await api.deleteSession(id);
      set((st) => ({
        sessions: st.sessions.filter((s) => s.session_id !== id),
        currentSessionId: st.currentSessionId === id ? null : st.currentSessionId,
        messages: st.currentSessionId === id ? [] : st.messages,
      }));
    } catch (e) { set({ error: e.message }); }
  },
  renameSession: async (id, title) => {
    // Optimistic: update sidebar immediately, then sync to server.
    set((st) => ({
      sessions: st.sessions.map((s) =>
        s.session_id === id ? { ...s, title } : s
      ),
    }));
    try {
      await api.renameSession(id, title);
    } catch (e) { set({ error: e.message }); }
  },
  sendMessage: async (text) => {
    const sid = get().currentSessionId;
    if (!sid || !text.trim()) return;
    // Optimistic: render the user message + a typing placeholder right away.
    const tempUserId = `pending-user-${Date.now()}`;
    const tempAsstId = `pending-asst-${Date.now()}`;
    const now = new Date().toISOString();
    set((st) => ({
      sending: true,
      messages: [
        ...st.messages,
        { message_id: tempUserId, role: "user", content: text, created_at: now, cited_chunks: [] },
        { message_id: tempAsstId, role: "assistant", content: "…", created_at: now, cited_chunks: [], pending: true },
      ],
    }));
    try {
      const resp = await api.sendMessage(sid, text);
      // Backend returns {messages: [...], session_title}. Replace placeholders.
      set((st) => {
        const filtered = st.messages.filter(
          (m) => m.message_id !== tempUserId && m.message_id !== tempAsstId
        );
        const next = { messages: [...filtered, ...(resp.messages || [])], sending: false };
        if (resp.session_title) {
          next.sessions = st.sessions.map((s) =>
            s.session_id === sid ? { ...s, title: resp.session_title } : s
          );
        }
        return next;
      });
      // Refresh quota after each turn
      get().loadUsage();
    } catch (e) {
      set((st) => ({
        sending: false,
        error: e.message,
        messages: st.messages.map((m) =>
          m.message_id === tempAsstId
            ? { ...m, content: `Failed: ${e.message}`, pending: false }
            : m
        ),
      }));
    }
  },
  uploadDocument: async (file) => {
    // Optimistic placeholder so the user gets instant feedback in the chat.
    const sid = get().currentSessionId;
    const tempId = `pending-upload-${Date.now()}`;
    if (sid) {
      set((st) => ({
        messages: [
          ...st.messages,
          {
            message_id: tempId,
            role: "system",
            content: `Uploading ${file.name}…`,
            created_at: new Date().toISOString(),
            cited_chunks: [],
            pending: true,
          },
        ],
      }));
    }
    try {
      const doc = await api.uploadDocument(file, sid);
      // Replace the optimistic placeholder by re-fetching the canonical
      // messages list (the server inserted a 'system' row).
      if (sid) {
        const messages = await api.listMessages(sid);
        set((st) => ({ documents: [doc, ...st.documents], messages }));
      } else {
        set((st) => ({ documents: [doc, ...st.documents] }));
      }
    } catch (e) {
      set((st) => ({
        error: e.message,
        messages: st.messages.map((m) =>
          m.message_id === tempId
            ? { ...m, content: `Upload failed: ${e.message}`, pending: false }
            : m
        ),
      }));
    }
  },
}));

// ---------- Icons (inline SVG to avoid extra deps) ----------
const Icon = (path, props = {}) =>
  h("svg", {
    xmlns: "http://www.w3.org/2000/svg",
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    ...props,
  }, path);

const PlusIcon = (p) => Icon([
  h("line", { key: 1, x1: 12, y1: 5, x2: 12, y2: 19 }),
  h("line", { key: 2, x1: 5, y1: 12, x2: 19, y2: 12 }),
], p);
const MsgIcon = (p) => Icon(
  h("path", { d: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" }),
  p
);
const TrashIcon = (p) => Icon([
  h("polyline", { key: 1, points: "3 6 5 6 21 6" }),
  h("path", { key: 2, d: "M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" }),
  h("path", { key: 3, d: "M10 11v6" }),
  h("path", { key: 4, d: "M14 11v6" }),
], p);
const SendIcon = (p) => Icon([
  h("line", { key: 1, x1: 22, y1: 2, x2: 11, y2: 13 }),
  h("polygon", { key: 2, points: "22 2 15 22 11 13 2 9 22 2" }),
], p);
const PaperclipIcon = (p) => Icon(
  h("path", { d: "M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.48-8.48l9.19-9.19a4 4 0 0 1 5.66 5.66L9.41 17.41a2 2 0 0 1-2.83-2.83l8.49-8.48" }),
  p
);
const FileIcon = (p) => Icon([
  h("path", { key: 1, d: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" }),
  h("polyline", { key: 2, points: "14 2 14 8 20 8" }),
], p);

// ---------- Components ----------
function fmtNum(n) {
  if (n == null) return "—";
  return n.toLocaleString();
}

function UsageTracker() {
  const usage = useChat((s) => s.usage);
  if (!usage) {
    return h("div", { className: "text-right text-xs text-white/60" }, "Quota loading…");
  }
  const pct = Math.min(100, usage.percent_used);
  const barColor =
    pct > 90 ? "bg-red-400" :
    pct > 70 ? "bg-yellow-300" :
    "bg-emerald-300";
  return h("div", { className: "text-right" },
    h("p", { className: "text-xs uppercase tracking-wider text-white/60" }, "Tokens"),
    h("div", { className: "text-sm font-medium tabular-nums" },
      h("span", null, fmtNum(usage.used)),
      h("span", { className: "text-white/50" }, " / "),
      h("span", null, fmtNum(usage.limit))
    ),
    h("div", { className: "mt-1 w-40 h-1.5 bg-white/20 rounded-full overflow-hidden" },
      h("div", {
        className: `h-full ${barColor} transition-all`,
        style: { width: `${pct}%` },
      })
    ),
    h("p", { className: "text-[10px] text-white/60 mt-1 tabular-nums" },
      `${fmtNum(usage.remaining)} remaining (${usage.percent_used}%)`
    )
  );
}

function Header() {
  const email = useChat((s) => s.email);
  return h("header", { className: "bg-oneok text-white border-b border-oneok-dark" },
    h("div", { className: "px-6 h-16 flex items-center justify-between" },
      h("div", { className: "flex items-center gap-4" },
        h("div", { className: "bg-white rounded px-2 py-1 flex items-center" },
          h("img", { src: "/oneok-logo.png", alt: "ONEOK", className: "h-8 w-auto" })
        ),
        h("div", null,
          h("h1", { className: "text-lg font-semibold leading-tight" }, "Document Assistant"),
          h("p", { className: "text-xs text-white/70" }, "Chat with your documents")
        )
      ),
      h("div", { className: "flex items-center gap-6" },
        h(UsageTracker),
        h("div", { className: "text-right" },
          h("p", { className: "text-xs uppercase tracking-wider text-white/60" }, "Signed in"),
          h("p", { className: "text-sm font-medium" }, email ?? "loading...")
        )
      )
    )
  );
}

function SessionRow({ s, isActive, onSelect, onDelete, onRename }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(s.title || "");
  const inputRef = useRef(null);

  useEffect(() => {
    if (editing && inputRef.current) {
      inputRef.current.focus();
      inputRef.current.select();
    }
  }, [editing]);

  const commit = () => {
    const t = draft.trim();
    setEditing(false);
    if (t && t !== s.title) onRename(s.session_id, t);
    else setDraft(s.title || "");
  };

  return h("div", {
    className: `group flex items-center gap-2 px-3 py-2 rounded-md text-sm cursor-pointer ${
      isActive ? "bg-oneok/10 text-oneok" : "text-slate-700 hover:bg-slate-100"
    }`,
    onClick: () => !editing && onSelect(s.session_id),
    onDoubleClick: (e) => { e.stopPropagation(); setDraft(s.title || ""); setEditing(true); },
    title: editing ? "" : "Double-click to rename",
  },
    h(MsgIcon, { className: "h-4 w-4 shrink-0" }),
    editing
      ? h("input", {
          ref: inputRef,
          value: draft,
          onChange: (e) => setDraft(e.target.value),
          onBlur: commit,
          onKeyDown: (e) => {
            if (e.key === "Enter") { e.preventDefault(); commit(); }
            if (e.key === "Escape") { setDraft(s.title || ""); setEditing(false); }
          },
          onClick: (e) => e.stopPropagation(),
          className: "flex-1 bg-white border border-oneok rounded px-1.5 py-0.5 text-sm outline-none",
        })
      : h("span", { className: "flex-1 truncate" }, s.title || "Untitled"),
    !editing && h("button", {
      onClick: (e) => { e.stopPropagation(); setDraft(s.title || ""); setEditing(true); },
      className: "opacity-0 group-hover:opacity-100 text-slate-400 hover:text-oneok px-1",
      title: "Rename",
    }, "✎"),
    !editing && h("button", {
      onClick: (e) => {
        e.stopPropagation();
        if (confirm("Delete this chat?")) onDelete(s.session_id);
      },
      className: "opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-500",
    }, h(TrashIcon, { className: "h-4 w-4" }))
  );
}

function Sidebar() {
  const sessions = useChat((s) => s.sessions);
  const currentSessionId = useChat((s) => s.currentSessionId);
  const newSession = useChat((s) => s.newSession);
  const selectSession = useChat((s) => s.selectSession);
  const deleteSession = useChat((s) => s.deleteSession);
  const renameSession = useChat((s) => s.renameSession);

  return h("aside", { className: "w-72 bg-white border-r border-slate-200 flex flex-col" },
    h("div", { className: "p-3 border-b border-slate-200" },
      h("button", {
        onClick: () => newSession(),
        className: "w-full flex items-center justify-center gap-2 px-3 py-2 rounded-md bg-oneok text-white hover:bg-oneok-dark transition-colors font-medium text-sm",
      },
        h(PlusIcon, { className: "h-4 w-4" }),
        "New Chat"
      )
    ),
    h("div", { className: "flex-1 overflow-y-auto p-2" },
      sessions.length === 0
        ? h("p", { className: "text-sm text-slate-400 px-2 py-3" },
            "No chats yet. Start a new conversation above."
          )
        : h("ul", { className: "space-y-1" },
            sessions.map((s) =>
              h("li", { key: s.session_id },
                h(SessionRow, {
                  s,
                  isActive: s.session_id === currentSessionId,
                  onSelect: selectSession,
                  onDelete: deleteSession,
                  onRename: renameSession,
                })
              )
            )
          )
    ),
    h("div", { className: "p-3 border-t border-slate-200 text-xs text-slate-400" },
      "Lakebase-backed chat history"
    )
  );
}

function MessageRow({ message }) {
  const [expanded, setExpanded] = useState(null);
  const isUser = message.role === "user";
  const isSystem = message.role === "system";

  if (isSystem) {
    return h("div", { className: "flex justify-center" },
      h("div", {
        className: `inline-flex items-center gap-2 px-3 py-1.5 rounded-full text-xs ${
          message.pending
            ? "bg-slate-100 text-slate-500"
            : "bg-oneok/10 text-oneok"
        }`,
      },
        h(PaperclipIcon, { className: "h-3.5 w-3.5" }),
        h("span", null, message.content)
      )
    );
  }

  const cited = message.cited_chunks || [];
  // Group cited chunks by doc_id, preserving first-seen filename.
  const byDoc = {};
  for (const c of cited) {
    if (!byDoc[c.doc_id]) {
      byDoc[c.doc_id] = { doc_id: c.doc_id, filename: c.filename, chunks: [] };
    }
    byDoc[c.doc_id].chunks.push(c);
  }
  const sources = Object.values(byDoc);

  return h("div", {
    className: `flex ${isUser ? "justify-end" : "justify-start"}`,
  },
    h("div", {
      className: `max-w-[75%] rounded-lg px-4 py-2.5 text-sm shadow-sm ${
        isUser
          ? "bg-oneok text-white whitespace-pre-wrap"
          : "bg-white text-slate-800 border border-slate-200"
      }`,
    },
      message.pending
        ? h("div", { className: "flex items-center gap-1 py-1" },
            h("span", { className: "w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce", style: { animationDelay: "0ms" } }),
            h("span", { className: "w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce", style: { animationDelay: "150ms" } }),
            h("span", { className: "w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce", style: { animationDelay: "300ms" } }),
          )
        : h("div", { className: "whitespace-pre-wrap" }, message.content),
      !isUser && sources.length > 0 && h("div", {
        className: "mt-3 border-t border-slate-200 pt-2",
      },
        h("div", {
          className: "text-xs uppercase tracking-wider text-slate-400 mb-1",
        }, "Sources"),
        h("div", { className: "flex flex-wrap gap-1.5" },
          sources.map((s) =>
            h("button", {
              key: s.doc_id,
              type: "button",
              onClick: () =>
                setExpanded(expanded === s.doc_id ? null : s.doc_id),
              className:
                "inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded bg-slate-100 hover:bg-slate-200 text-slate-700",
              title: s.filename,
            },
              h(FileIcon, { className: "h-3 w-3" }),
              h("span", { className: "max-w-[180px] truncate" }, s.filename),
            )
          )
        ),
        expanded && h("div", { className: "mt-2 space-y-2" },
          (sources.find((s) => s.doc_id === expanded)?.chunks || []).map((c) =>
            h("div", {
              key: c.chunk_id,
              className:
                "text-xs bg-slate-50 border border-slate-200 rounded p-2 text-slate-700 whitespace-pre-wrap",
            }, c.chunk_text)
          )
        )
      )
    )
  );
}

function ChatPanel() {
  const currentSessionId = useChat((s) => s.currentSessionId);
  const messages = useChat((s) => s.messages);
  const sending = useChat((s) => s.sending);
  const send = useChat((s) => s.sendMessage);
  const documents = useChat((s) => s.documents);
  const upload = useChat((s) => s.uploadDocument);

  const [text, setText] = useState("");
  const fileRef = useRef(null);
  const bottomRef = useRef(null);

  useEffect(() => {
    if (bottomRef.current) bottomRef.current.scrollIntoView({ behavior: "smooth" });
  }, [messages.length]);

  if (!currentSessionId) {
    return h("div", { className: "flex-1 flex items-center justify-center text-center px-8" },
      h("div", { className: "max-w-md" },
        h("h2", { className: "text-xl font-semibold text-slate-700 mb-2" },
          "Select a chat or start a new one."
        ),
        h("p", { className: "text-sm text-slate-500" },
          "Your chat history and uploaded documents are stored privately in Lakebase, scoped to your account via Postgres row-level security."
        )
      )
    );
  }

  const onSubmit = async (e) => {
    e.preventDefault();
    if (!text.trim() || sending) return;
    const t = text;
    setText("");
    await send(t);
  };
  const onFile = async (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    await upload(f);
    if (fileRef.current) fileRef.current.value = "";
  };

  return h("div", { className: "flex-1 flex flex-col bg-slate-50" },
    documents.length > 0 &&
      h("div", { className: "border-b border-slate-200 bg-white px-6 py-2 flex items-center gap-3 overflow-x-auto" },
        h("span", { className: "text-xs text-slate-500 shrink-0" }, "Library:"),
        documents.map((d) =>
          h("a", {
            key: d.doc_id,
            href: `/api/documents/${d.doc_id}/download`,
            target: "_blank",
            rel: "noopener noreferrer",
            className: "flex items-center gap-1.5 text-xs bg-slate-100 hover:bg-oneok/10 hover:text-oneok text-slate-700 px-2 py-1 rounded shrink-0 transition-colors",
            title: `Open ${d.filename}`,
          },
            h(FileIcon, { className: "h-3 w-3" }),
            h("span", { className: "max-w-[160px] truncate" }, d.filename)
          )
        )
      ),

    h("div", { className: "flex-1 overflow-y-auto px-6 py-6" },
      h("div", { className: "max-w-3xl mx-auto space-y-4" },
        messages.length === 0 &&
          h("p", { className: "text-center text-sm text-slate-400 py-12" },
            "No messages yet. Ask a question to get started."
          ),
        messages.map((m) => h(MessageRow, { key: m.message_id, message: m })),
        h("div", { ref: bottomRef })
      )
    ),

    h("form", { onSubmit, className: "border-t border-slate-200 bg-white px-6 py-4" },
      h("div", { className: "max-w-3xl mx-auto flex items-end gap-2" },
        h("input", { ref: fileRef, type: "file", className: "hidden", onChange: onFile, accept: "*/*" }),
        h("button", {
          type: "button",
          onClick: () => fileRef.current && fileRef.current.click(),
          className: "h-11 w-11 shrink-0 flex items-center justify-center rounded-md text-slate-500 hover:bg-slate-100",
          title: "Attach a document",
        }, h(PaperclipIcon, { className: "h-5 w-5" })),
        h("textarea", {
          value: text,
          onChange: (e) => setText(e.target.value),
          onKeyDown: (e) => {
            if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); onSubmit(e); }
          },
          rows: 1,
          placeholder: "Ask a question about your documents...",
          className: "flex-1 resize-none rounded-md border border-slate-300 px-3 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-oneok",
        }),
        h("button", {
          type: "submit",
          disabled: sending || !text.trim(),
          className: "h-11 px-4 shrink-0 flex items-center gap-2 rounded-md bg-oneok text-white font-medium text-sm hover:bg-oneok-dark disabled:opacity-50 disabled:cursor-not-allowed",
        }, h(SendIcon, { className: "h-4 w-4" }), "Send")
      )
    )
  );
}

function App() {
  const loadMe = useChat((s) => s.loadMe);
  const loadSessions = useChat((s) => s.loadSessions);
  const loadDocuments = useChat((s) => s.loadDocuments);
  const loadUsage = useChat((s) => s.loadUsage);
  const error = useChat((s) => s.error);

  useEffect(() => { loadMe(); loadSessions(); loadDocuments(); loadUsage(); }, []);

  return h("div", { className: "h-full flex flex-col" },
    h(Header),
    error && h("div", {
      className: "bg-red-50 border-b border-red-200 text-red-800 text-xs px-6 py-2"
    }, error),
    h("div", { className: "flex-1 flex min-h-0" }, h(Sidebar), h(ChatPanel))
  );
}

createRoot(document.getElementById("root")).render(h(App));
