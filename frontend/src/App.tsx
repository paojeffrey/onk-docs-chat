import { useEffect } from "react";
import { Header } from "./components/Header";
import { Sidebar } from "./components/Sidebar";
import { ChatPanel } from "./components/ChatPanel";
import { useChat } from "./store/chat";

export default function App() {
  const loadMe = useChat((s) => s.loadMe);
  const loadSessions = useChat((s) => s.loadSessions);
  const loadDocuments = useChat((s) => s.loadDocuments);
  const error = useChat((s) => s.error);

  useEffect(() => {
    loadMe();
    loadSessions();
    loadDocuments();
  }, [loadMe, loadSessions, loadDocuments]);

  return (
    <div className="h-full flex flex-col">
      <Header />
      {error && (
        <div className="bg-red-50 border-b border-red-200 text-red-800 text-xs px-6 py-2">
          {error}
        </div>
      )}
      <div className="flex-1 flex min-h-0">
        <Sidebar />
        <ChatPanel />
      </div>
    </div>
  );
}
