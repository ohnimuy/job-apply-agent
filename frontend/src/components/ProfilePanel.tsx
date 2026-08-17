import { useState } from "react";
import { api, type ProfileOut } from "../api/client";
import { Markdown } from "./Markdown";

export function ProfilePanel() {
  const [open, setOpen] = useState(false);
  const [profile, setProfile] = useState<ProfileOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function openModal() {
    setOpen(true);
    setError(null);
    setLoading(true);
    try {
      const data = await api.getProfile();
      setProfile(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "프로필을 불러오지 못했습니다.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="panel">
      <h2>내 프로필</h2>
      <div className="muted small">
        내가 입력한 이력 원장(career ledger) 전체를 볼 수 있습니다. 채팅으로 자유롭게
        말하거나("최근에 이직했어"), 이력서 URL을 채팅에 붙여넣거나, 채팅창의 📎 버튼으로
        이력서 파일(PDF/DOCX/TXT)을 첨부해서 채울 수 있습니다.
      </div>
      <button onClick={openModal} className="secondary">
        내 프로필 보기
      </button>

      {open && (
        <div className="modal-overlay" onClick={() => setOpen(false)}>
          <div className="modal-content" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <h3>내 이력 원장</h3>
              <button onClick={() => setOpen(false)} className="secondary">
                닫기
              </button>
            </div>
            {loading && <div className="muted">불러오는 중...</div>}
            {error && <div className="error-text small">{error}</div>}
            {profile && (
              <>
                {profile.gaps.length > 0 && (
                  <div className="profile-gaps">
                    <strong>부족한 점</strong>
                    <ul>
                      {profile.gaps.map((g, i) => (
                        <li key={i}>{g}</li>
                      ))}
                    </ul>
                  </div>
                )}
                <div className="profile-rendered-text">
                  <Markdown text={profile.rendered_text} />
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
