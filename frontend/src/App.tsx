import { useEffect, useState, type FormEvent } from "react";
import { api } from "./api/client";
import { ChatWindow } from "./components/ChatWindow";
import { QueuePanel } from "./components/QueuePanel";
import { LoginPanel } from "./components/LoginPanel";
import { ProfilePanel } from "./components/ProfilePanel";
import "./App.css";

function LoginScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api.login(email, password);
      onLoggedIn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "로그인에 실패했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-screen">
      <form onSubmit={submit}>
        <h1>job-apply-agent</h1>
        <input
          type="email"
          placeholder="이메일"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          autoFocus
        />
        <input
          type="password"
          placeholder="비밀번호"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
        />
        <button type="submit" disabled={busy}>
          로그인
        </button>
        {error && <div className="error">{error}</div>}
      </form>
    </div>
  );
}

export default function App() {
  const [loggedIn, setLoggedIn] = useState(false);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    if (loggedIn && !sessionId) {
      api.createChatSession().then((s) => setSessionId(s.id));
    }
  }, [loggedIn, sessionId]);

  if (!loggedIn) {
    return <LoginScreen onLoggedIn={() => setLoggedIn(true)} />;
  }

  if (!sessionId) {
    return <div className="muted center-screen">채팅 세션을 여는 중...</div>;
  }

  return (
    <div className="app-layout">
      <div className="app-main">
        <ChatWindow sessionId={sessionId} onQueueChanged={() => setRefreshKey((k) => k + 1)} />
      </div>
      <div className="app-sidebar">
        <QueuePanel refreshKey={refreshKey} />
        <LoginPanel />
        <ProfilePanel />
      </div>
    </div>
  );
}
