import { Plus, MessageSquare, Trash2 } from "lucide-react";
import { useChat } from "../store/chat";

export function Sidebar() {
  const sessions = useChat((s) => s.sessions);
  const currentSessionId = useChat((s) => s.currentSessionId);
  const newSession = useChat((s) => s.newSession);
  const selectSession = useChat((s) => s.selectSession);
  const deleteSession = useChat((s) => s.deleteSession);

  return (
    <aside className="w-72 bg-white border-r border-slate-200 flex flex-col">
      <div className="p-3 border-b border-slate-200">
        <button
          onClick={() => newSession()}
          className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-md bg-oneok text-white hover:bg-oneok-dark transition-colors font-medium text-sm"
        >
          <Plus className="h-4 w-4" />
          New Chat
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2">
        {sessions.length === 0 ? (
          <p className="text-sm text-slate-400 px-2 py-3">
            No chats yet. Start a new conversation above.
          </p>
        ) : (
          <ul className="space-y-1">
            {sessions.map((s) => {
              const isActive = s.session_id === currentSessionId;
              return (
                <li key={s.session_id}>
                  <div
                    className={`group flex items-center gap-2 rounded-md px-2 py-2 text-sm cursor-pointer ${
                      isActive
                        ? "bg-oneok/10 text-oneok"
                        : "text-slate-700 hover:bg-slate-100"
                    }`}
                    onClick={() => selectSession(s.session_id)}
                  >
                    <MessageSquare className="h-4 w-4 shrink-0" />
                    <span className="flex-1 truncate">
                      {s.title || "Untitled"}
                    </span>
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        if (confirm("Delete this chat?")) {
                          deleteSession(s.session_id);
                        }
                      }}
                      className="opacity-0 group-hover:opacity-100 text-slate-400 hover:text-red-500"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      <div className="p-3 border-t border-slate-200 text-xs text-slate-400">
        Lakebase-backed chat history
      </div>
    </aside>
  );
}
