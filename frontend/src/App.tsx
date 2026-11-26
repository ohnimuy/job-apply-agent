import { useEffect, useState, type FormEvent } from "react";
import { api, setUnauthorizedHandler } from "./api/client";
import { ChatWindow } from "./components/ChatWindow";
import { QueuePanel } from "./components/QueuePanel";
import { LoginPanel } from "./components/LoginPanel";
import { ProfilePanel } from "./components/ProfilePanel";
import "./App.css";

function AuthScreen({ onLoggedIn }: { onLoggedIn: () => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function toggleMode() {
    setMode((m) => (m === "login" ? "signup" : "login"));
    setError(null);
    setPassword("");
    setConfirmPassword("");
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (mode === "signup" && password !== confirmPassword) {
      setError("비밀번호가 일치하지 않습니다.");
      return;
    }
    setBusy(true);
    try {
      if (mode === "signup") {
        await api.register(email, password, name);
      } else {
        await api.login(email, password);
      }
      onLoggedIn();
    } catch (err) {
      setError(err instanceof Error ? err.message : "요청에 실패했습니다.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-screen">
      <form onSubmit={submit}>
        <h1>job-apply-agent</h1>
        {mode === "signup" && (
          <input
            type="text"
            placeholder="이름"
            value={name}
            onChange={(e) => setName(e.target.value)}
            autoFocus
          />
        )}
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
        {mode === "signup" && (
          <input
            type="password"
            placeholder="비밀번호 확인"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
          />
        )}
        <button type="submit" disabled={busy}>
          {mode === "signup" ? "회원가입" : "로그인"}
        </button>
        {error && <div className="error">{error}</div>}
        <button type="button" className="secondary mode-toggle" onClick={toggleMode}>
          {mode === "signup" ? "이미 계정이 있으신가요? 로그인" : "계정이 없으신가요? 회원가입"}
        </button>
      </form>
    </div>
  );
}

export default function App() {
  // null = 세션 확인 중 (초기 로딩), false = 미로그인, true = 로그인됨
  const [loggedIn, setLoggedIn] = useState<boolean | null>(null);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  // 앱 최초 마운트 시 기존 쿠키 세션 복구 시도 + 전역 401 핸들러 등록
  useEffect(() => {
    // 세션 만료나 쿠키 삭제로 401이 오면 자동으로 로그인 화면으로 전환
    setUnauthorizedHandler(() => {
      setLoggedIn(false);
      setSessionId(null);
    });

    // 이미 유효한 쿠키가 있으면 로그인 화면 없이 바로 진입
    api
      .me()
      .then(() => setLoggedIn(true))
      .catch(() => setLoggedIn(false));
  }, []);

  useEffect(() => {
    if (loggedIn && !sessionId) {
      api.createChatSession().then((s) => setSessionId(s.id));
    }
  }, [loggedIn, sessionId]);

  // 세션 확인 중 (쿠키 유효성 검사 전)
  if (loggedIn === null) {
    return <div className="muted center-screen">로딩 중...</div>;
  }

  if (!loggedIn) {
    return <AuthScreen onLoggedIn={() => setLoggedIn(true)} />;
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
