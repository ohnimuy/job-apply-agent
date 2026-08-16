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

export function QueuePanel({ refreshKey }: Props) {
  const [items, setItems] = useState<QueueItem[]>([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setLoading(true);
    api
      .listQueue()
      .then(setItems)
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, [refreshKey]);

  return (
    <div className="panel">
      <h2>대기열</h2>
      {loading && <div className="muted">불러오는 중...</div>}
      {!loading && items.length === 0 && <div className="muted">아직 항목이 없습니다.</div>}
      <div className="queue-list">
        {items.map((item) => (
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
    </div>
  );
}
