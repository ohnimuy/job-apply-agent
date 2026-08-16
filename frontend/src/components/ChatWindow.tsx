import { useEffect, useRef, useState } from "react";
import { WS_BASE_URL, type ChatEvent } from "../api/client";
import { ApprovalPrompt } from "./ApprovalPrompt";

interface ChatMessage {
  id: number;
  role: "user" | "assistant" | "tool";
  text: string;
}

interface Props {
  sessionId: string;
  onQueueChanged: () => void;
}

export function ChatWindow({ sessionId, onQueueChanged }: Props) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [pendingApprovalItemId, setPendingApprovalItemId] = useState<string | null>(null);
  const [connected, setConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const nextId = useRef(0);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  function addMessage(role: ChatMessage["role"], text: string) {
    setMessages((prev) => [...prev, { id: nextId.current++, role, text }]);
  }

  useEffect(() => {
    const ws = new WebSocket(`${WS_BASE_URL}/chat/ws/${sessionId}`);
    wsRef.current = ws;
    ws.onopen = () => setConnected(true);
    ws.onclose = () => setConnected(false);
    ws.onmessage = (event) => {
      const data: ChatEvent = JSON.parse(event.data);
      if (data.type === "text") {
        addMessage("assistant", data.text);
      } else if (data.type === "tool_call") {
        addMessage("tool", `🔧 ${data.name} 처리 중...`);
      } else if (data.type === "tool_result") {
        if (data.name === "add_jd" && data.result?.status === "drafted") {
          setPendingApprovalItemId(data.result.id as string);
          onQueueChanged();
        }
        if (data.name === "approve_batch" || data.name === "run_executor" || data.name === "skip_items") {
          onQueueChanged();
        }
      }
    };
    return () => ws.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pendingApprovalItemId]);

  function send() {
    const text = input.trim();
    if (!text || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;
    addMessage("user", text);
    wsRef.current.send(text);
    setInput("");
  }

  return (
    <div className="chat-window">
      <div className="chat-status">{connected ? "연결됨" : "연결 중..."}</div>
      <div className="chat-messages">
        {messages.length === 0 && (
          <div className="muted">
            채용공고 URL이나 텍스트를 붙여넣어보세요. 예: "이 공고 좀 봐줘: (JD 본문)"
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={`chat-bubble chat-bubble-${m.role}`}>
            {m.text}
          </div>
        ))}
        {pendingApprovalItemId && (
          <ApprovalPrompt
            itemId={pendingApprovalItemId}
            onResolved={() => {
              setPendingApprovalItemId(null);
              onQueueChanged();
            }}
          />
        )}
        <div ref={bottomRef} />
      </div>
      <div className="chat-input-row">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && send()}
          placeholder="메시지를 입력하세요"
        />
        <button onClick={send} disabled={!connected}>
          보내기
        </button>
      </div>
    </div>
  );
}
