import { create } from "zustand";
import { api, type Message, type Session, type DocumentMeta } from "../lib/api";

type ChatState = {
  email: string | null;
  sessions: Session[];
  currentSessionId: string | null;
  messages: Message[];
  documents: DocumentMeta[];
  sending: boolean;
  error: string | null;

  loadMe: () => Promise<void>;
  loadSessions: () => Promise<void>;
  loadDocuments: () => Promise<void>;
  selectSession: (id: string) => Promise<void>;
  newSession: () => Promise<void>;
  deleteSession: (id: string) => Promise<void>;
  sendMessage: (text: string) => Promise<void>;
  uploadDocument: (file: File) => Promise<void>;
};

export const useChat = create<ChatState>((set, get) => ({
  email: null,
  sessions: [],
  currentSessionId: null,
  messages: [],
  documents: [],
  sending: false,
  error: null,

  loadMe: async () => {
    try {
      const me = await api.me();
      set({ email: me.email });
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  loadSessions: async () => {
    try {
      const sessions = await api.listSessions();
      set({ sessions, error: null });
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  loadDocuments: async () => {
    try {
      const documents = await api.listDocuments();
      set({ documents });
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  selectSession: async (id) => {
    set({ currentSessionId: id, messages: [] });
    try {
      const messages = await api.listMessages(id);
      set({ messages });
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  newSession: async () => {
    try {
      const s = await api.createSession();
      set((st) => ({
        sessions: [s, ...st.sessions],
        currentSessionId: s.session_id,
        messages: [],
      }));
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  deleteSession: async (id) => {
    try {
      await api.deleteSession(id);
      set((st) => ({
        sessions: st.sessions.filter((s) => s.session_id !== id),
        currentSessionId:
          st.currentSessionId === id ? null : st.currentSessionId,
        messages: st.currentSessionId === id ? [] : st.messages,
      }));
    } catch (e: any) {
      set({ error: e.message });
    }
  },

  sendMessage: async (text) => {
    const sid = get().currentSessionId;
    if (!sid || !text.trim()) return;
    set({ sending: true });
    try {
      const appended = await api.sendMessage(sid, text);
      set((st) => ({ messages: [...st.messages, ...appended], sending: false }));
    } catch (e: any) {
      set({ error: e.message, sending: false });
    }
  },

  uploadDocument: async (file) => {
    try {
      const doc = await api.uploadDocument(file);
      set((st) => ({ documents: [doc, ...st.documents] }));
    } catch (e: any) {
      set({ error: e.message });
    }
  },
}));
