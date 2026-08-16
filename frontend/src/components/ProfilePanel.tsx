import { useState, type ChangeEvent } from "react";
import { api, type ProfileOut } from "../api/client";

export function ProfilePanel() {
  const [open, setOpen] = useState(false);
  const [profile, setProfile] = useState<ProfileOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadMessage, setUploadMessage] = useState<string | null>(null);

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

  async function uploadResume(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // 같은 파일을 다시 선택해도 onChange가 또 발생하게
    if (!file) return;

    setUploading(true);
    setUploadMessage(null);
    try {
      const data = await api.importResumeFile(file);
      setProfile(data); // 모달이 열려 있으면 바로 반영
      setUploadMessage(`"${file.name}"의 내용을 프로필에 반영했습니다.`);
    } catch (err) {
      setUploadMessage(err instanceof Error ? err.message : "이력서 업로드에 실패했습니다.");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="panel">
      <h2>내 프로필</h2>
      <div className="muted small">
        내가 입력한 이력 원장(career ledger) 전체를 볼 수 있습니다. 채팅으로 자유롭게
        말하거나("최근에 이직했어"), 이력서 URL을 채팅에 붙여넣거나, 아래에서 이력서
        파일(PDF/DOCX/TXT)을 올려서 채울 수 있습니다.
      </div>
      <button onClick={openModal} className="secondary">
        내 프로필 보기
      </button>
      <label className="resume-upload-label">
        <input
          type="file"
          accept=".pdf,.docx,.txt,.md"
          onChange={uploadResume}
          disabled={uploading}
        />
        {uploading ? "업로드 중..." : "이력서 파일로 가져오기"}
      </label>
      {uploadMessage && <div className="muted small">{uploadMessage}</div>}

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
                <pre className="profile-rendered-text">{profile.rendered_text}</pre>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
