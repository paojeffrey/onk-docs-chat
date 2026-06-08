import { useChat } from "../store/chat";

export function Header() {
  const email = useChat((s) => s.email);

  return (
    <header className="bg-oneok text-white border-b border-oneok-dark">
      <div className="px-6 h-16 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="bg-white rounded px-2 py-1 flex items-center">
            <img
              src="/oneok-logo.png"
              alt="ONEOK"
              className="h-8 w-auto"
            />
          </div>
          <div>
            <h1 className="text-lg font-semibold leading-tight">
              Document Assistant
            </h1>
            <p className="text-xs text-white/70">
              Chat with your documents
            </p>
          </div>
        </div>
        <div className="text-right">
          <p className="text-xs uppercase tracking-wider text-white/60">
            Signed in
          </p>
          <p className="text-sm font-medium">{email ?? "loading..."}</p>
        </div>
      </div>
    </header>
  );
}
