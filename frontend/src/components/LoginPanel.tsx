import { useEffect, useState } from "react";
import { api, type PlatformStatus } from "../api/client";

export function LoginPanel() {
  const [platforms, setPlatforms] = useState<PlatformStatus[]>([]);
  const [pendingToken, setPendingToken] = useState<Record<string, string>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});

  function refresh() {
    api
      .listPlatforms()
      .then(setPlatforms)
      .catch(() => setPlatforms([]));
  }

  useEffect(() => {
    refresh();
  }, []);

  async function startLogin(platform: string) {
    // 백엔드가 이미 헤드풀 Playwright 브라우저를 새 OS 창으로 띄운다
    // (src/agents/executor.py의 start_login()). 여기서 window.open()까지
    // 하면 로그인해도 세션이 저장되지 않는 별개의 탭이 하나 더 열려서
    // 사용자가 "어느 창에서 로그인해야 하지" 헷갈리게 된다 - 호출만 하면 된다.
    const { token } = await api.startLogin(platform);
    setPendingToken((prev) => ({ ...prev, [platform]: token }));
    setErrors((prev) => ({ ...prev, [platform]: "" }));
  }

  async function confirmLogin(platform: string) {
    const token = pendingToken[platform];
    if (!token) return;
    try {
      await api.confirmLogin(platform, token);
      setPendingToken((prev) => {
        const next = { ...prev };
        delete next[platform];
        return next;
      });
      setErrors((prev) => ({ ...prev, [platform]: "" }));
      refresh();
    } catch (err) {
      // 백엔드가 "아직 로그인 페이지에 머물러 있음" 등을 감지하면 여기로 온다
      // (src/agents/executor.py의 confirm_login() 검증) - 토큰은 그대로 살아있으니
      // 사용자가 실제로 로그인한 뒤 같은 버튼을 다시 누르면 된다.
      setErrors((prev) => ({
        ...prev,
        [platform]: err instanceof Error ? err.message : "로그인 확인에 실패했습니다.",
      }));
    }
  }

  return (
    <div className="panel">
      <h2>플랫폼 로그인</h2>
      <div className="muted small">
        로그인을 누르면 이 컴퓨터에서 브라우저 창이 새로 열립니다 (백엔드와 같은 머신일 때만 동작).
      </div>
      {platforms.map((p) => {
        const pending = Boolean(pendingToken[p.platform]);
        return (
          <div key={p.platform}>
            <div className="login-row">
              <span>{p.platform}</span>
              <span
                className={
                  p.logged_in ? "login-status-ok" : pending ? "login-status-pending" : "login-status-none"
                }
              >
                {p.logged_in ? "로그인됨" : pending ? "확인 대기 중" : "미로그인"}
              </span>
              {pending ? (
                <button onClick={() => confirmLogin(p.platform)}>로그인했으면 확인</button>
              ) : (
                <button onClick={() => startLogin(p.platform)} className="secondary">
                  로그인
                </button>
              )}
            </div>
            {pending && !errors[p.platform] && (
              <div className="muted small">
                새로 열린 브라우저 창에서 실제로 로그인을 마친 뒤에 위 버튼을 눌러주세요. 아직
                "미로그인"입니다 - 브라우저 창이 열린 것만으로는 로그인된 게 아닙니다.
              </div>
            )}
            {errors[p.platform] && <div className="error-text small">{errors[p.platform]}</div>}
          </div>
        );
      })}
    </div>
  );
}
