import { useEffect, useState } from "react";
import { api, type QueueItem } from "../api/client";

interface Props {
  refreshKey: number;
}

const STATUS_LABELS: Record<string, string> = {
  drafted: "초안",
  approved: "승인됨",
  submitted: "제출완료",
  failed: "실패",
  skipped: "건너뜀",
};

// submitted/skipped는 이미 결론이 난 항목이라 더 이상 액션이 필요 없다 - 계속
// 쌓이기만 하는데 매번 전체 카드(부족한 점 문단까지)로 보여주면 실제로 지금
// 신경 써야 할 drafted/approved/failed가 그 사이에 파묻힌다. 실사용 중 대기열
// 카드를 20개까지 채워서 재현해보고 확인한 문제 - 두 그룹으로 나눠서 결론 난
// 항목은 기본적으로 접어둔다.
const HISTORY_STATUSES = new Set(["submitted", "skipped"]);

export function QueuePanel({ refreshKey }: Props) {
  const [items, setItems] = useState<QueueItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .listQueue()
      .then(setItems)
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  const active = items.filter((item) => !HISTORY_STATUSES.has(item.status));
  const history = items.filter((item) => HISTORY_STATUSES.has(item.status));

  return (
    <div className="panel">
      <h2>대기열</h2>
      {loading && <div className="muted">불러오는 중...</div>}
      {!loading && items.length === 0 && <div className="muted">아직 항목이 없습니다.</div>}
      {!loading && items.length > 0 && active.length === 0 && (
        <div className="muted small">진행 중인 항목이 없습니다.</div>
      )}
      <div className="queue-list">
        {active.map((item) => (
          <div key={item.id} className="queue-card">
            <div className="queue-card-header">
              <span className={`status-badge status-${item.status}`}>
                {STATUS_LABELS[item.status] ?? item.status}
              </span>
              <span className="queue-platform">{item.platform}</span>
            </div>
            <div className="queue-title">
              {item.company} · {item.job_title}
            </div>
            <div className="queue-score">적합도 {item.fit_score}점</div>
            {item.gaps.length > 0 && <div className="queue-gaps">부족한 점: {item.gaps.join(", ")}</div>}
            {item.error && <div className="queue-error">{item.error}</div>}
          </div>
        ))}
      </div>

      {history.length > 0 && (
        <div className="queue-history">
          <button className="queue-history-toggle secondary" onClick={() => setHistoryOpen((v) => !v)}>
            {historyOpen ? "지난 기록 접기" : `지난 기록 ${history.length}개 보기`}
          </button>
          {historyOpen && (
            <div className="queue-history-list">
              {history.map((item) => (
                <div key={item.id} className="queue-history-row">
                  <span className={`status-badge status-${item.status}`}>
                    {STATUS_LABELS[item.status] ?? item.status}
                  </span>
                  <span className="queue-history-title">
                    {item.company} · {item.job_title}
                  </span>
                  <span className="queue-history-score">{item.fit_score}점</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
