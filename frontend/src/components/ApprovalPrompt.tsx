import { useState } from "react";
import { api } from "../api/client";

interface Props {
  itemId: string;
  onResolved: () => void;
}

export function ApprovalPrompt({ itemId, onResolved }: Props) {
  const [busy, setBusy] = useState(false);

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
      <span>이 초안을 승인할까요?</span>
      <button disabled={busy} onClick={() => handle("approve")}>
        승인
      </button>
      <button disabled={busy} onClick={() => handle("skip")} className="secondary">
        건너뛰기
      </button>
    </div>
  );
}
