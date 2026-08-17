import { useEffect, useState } from "react";
import { api, type QueueItem } from "../api/client";
import { Markdown } from "./Markdown";

interface Props {
  itemId: string;
  onResolved: () => void;
}

// 승인/스킵을 결정하기 전에 실제로 나갈 이력서 요약/자기소개서 초안을 보여준다 -
// 예전엔 적합도 점수와 부족한 점만 보고 "승인"을 눌러야 했는데, 실제 지원자
// 입장에서는 내 이름으로 나갈 자기소개서를 한 번도 안 읽고 승인하는 셈이라
// 불안하다는 피드백을 받고 추가했다.
export function ApprovalPrompt({ itemId, onResolved }: Props) {
  const [busy, setBusy] = useState(false);
  const [item, setItem] = useState<QueueItem | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getQueueItem(itemId)
      .then(setItem)
      .catch((err) => setError(err instanceof Error ? err.message : "초안을 불러오지 못했습니다."));
  }, [itemId]);

  async function handle(action: "approve" | "skip") {
    setBusy(true);
    try {
      if (action === "approve") await api.approveItem(itemId);
      else await api.skipItem(itemId);
    } finally {
      setBusy(false);
      onResolved();
    }
  }

  return (
    <div className="approval-prompt">
      {error && <div className="error-text small">{error}</div>}
      {item && (
        <div className="approval-draft">
          <div className="approval-draft-section">
            <h4>이력서 요약 초안</h4>
            <Markdown text={item.draft_resume_summary} />
          </div>
          <div className="approval-draft-section">
            <h4>자기소개서 초안</h4>
            <Markdown text={item.draft_cover_letter} />
          </div>
        </div>
      )}
      <div className="approval-actions">
        <span>이 초안을 승인할까요?</span>
        <button disabled={busy} onClick={() => handle("approve")}>
          승인
        </button>
        <button disabled={busy} onClick={() => handle("skip")} className="secondary">
          건너뛰기
        </button>
      </div>
    </div>
  );
}
