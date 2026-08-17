import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { api, WS_BASE_URL, type ChatEvent } from "../api/client";
import { ApprovalPrompt } from "./ApprovalPrompt";
import { Markdown } from "./Markdown";

interface ChatMessage {
  id: number;
  role: "user" | "assistant" | "tool";
  text: string;
}

interface PendingAttachment {
  filename: string;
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
  const [waiting, setWaiting] = useState(false);
  const [attachment, setAttachment] = useState<PendingAttachment | null>(null);
  const [attaching, setAttaching] = useState(false);
  const [attachError, setAttachError] = useState<string | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const nextId = useRef(0);
  const bottomRef = useRef<HTMLDivElement | null>(null);
  // 지금 스트리밍 중인 assistant 말풍선의 id. null이면 다음 text_delta가
  // 새 말풍선을 시작한다 - tool_call/tool_result/done을 받으면 리셋해서
  // 그 다음 텍스트가 이전 말풍선에 이어붙지 않게 한다.
  const streamingIdRef = useRef<number | null>(null);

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
      if (data.type === "text_delta") {
        setWaiting(false);
        if (streamingIdRef.current === null) {
          const id = nextId.current++;
          streamingIdRef.current = id;
          setMessages((prev) => [...prev, { id, role: "assistant", text: data.text }]);
        } else {
          const id = streamingIdRef.current;
          setMessages((prev) => prev.map((m) => (m.id === id ? { ...m, text: m.text + data.text } : m)));
        }
      } else if (data.type === "tool_call") {
        setWaiting(false);
        streamingIdRef.current = null;
        addMessage("tool", `🔧 ${data.name} 처리 중...`);
      } else if (data.type === "tool_result") {
        streamingIdRef.current = null;
        if (data.name === "add_jd" && data.result?.status === "drafted") {
          setPendingApprovalItemId(data.result.id as string);
          onQueueChanged();
        }
        if (data.name === "approve_batch" || data.name === "run_executor" || data.name === "skip_items") {
          onQueueChanged();
        }
      } else if (data.type === "done") {
        setWaiting(false);
        streamingIdRef.current = null;
      }
    };
    return () => ws.close();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, pendingApprovalItemId]);

  async function attachFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    e.target.value = ""; // 같은 파일을 다시 선택해도 onChange가 또 발생하게
    if (!file) return;

    setAttaching(true);
    setAttachError(null);
    try {
      const result = await api.extractAttachmentText(file);
      setAttachment(result);
    } catch (err) {
      setAttachError(err instanceof Error ? err.message : "파일을 읽지 못했습니다.");
    } finally {
      setAttaching(false);
    }
  }

  function send() {
    const text = input.trim();
    if ((!text && !attachment) || !wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;

    // 채팅창에는 원문 첨부 텍스트를 그대로 도배하지 않고 파일명 칩만 보여준다.
    const displayText = attachment ? `${text}${text ? "\n" : ""}📎 ${attachment.filename}` : text;
    addMessage("user", displayText);

    // 실제로 Claude에게 보내는 내용에는 첨부 파일 전문을 접어 넣는다 -
    // 오케스트레이터의 SYSTEM_PROMPT가 "[첨부 파일: ...]" 형식을 보고
    // update_profile_freeform으로 반영하도록 안내되어 있다.
    const payload = attachment
      ? `${text}${text ? "\n\n" : ""}[첨부 파일: ${attachment.filename}]\n${attachment.text}`
      : text;
    wsRef.current.send(payload);
    streamingIdRef.current = null;
    setWaiting(true);

    setInput("");
    setAttachment(null);
    setAttachError(null);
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
            {m.role === "assistant" ? <Markdown text={m.text} /> : m.text}
          </div>
        ))}
        {waiting && streamingIdRef.current === null && (
          <div className="chat-bubble chat-bubble-assistant typing-indicator">
            <span className="typing-dot" />
            <span className="typing-dot" />
            <span className="typing-dot" />
          </div>
        )}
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
      {(attachment || attaching || attachError) && (
        <div className="chat-attachment-row">
          {attaching && (
            <span className="muted small attaching-indicator">
              <span className="typing-dot" />
              파일 읽는 중... (스캔된 PDF는 몇 초~십몇 초 더 걸릴 수 있어요)
            </span>
          )}
          {attachment && !attaching && (
            <span className="attachment-chip">
              📎 {attachment.filename}
              <button className="attachment-chip-remove" onClick={() => setAttachment(null)}>
                ✕
              </button>
            </span>
          )}
          {attachError && <span className="error-text small">{attachError}</span>}
        </div>
      )}
      <div className="chat-input-row">
        <label className="attach-button" title="파일 첨부 (이력서 PDF/DOCX/TXT)">
          <input type="file" accept=".pdf,.docx,.txt,.md" onChange={attachFile} disabled={attaching} />
          📎
        </label>
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && !waiting && send()}
          placeholder={waiting ? "응답을 기다리는 중..." : "메시지를 입력하세요 (이력서 파일도 첨부할 수 있어요)"}
          disabled={waiting}
        />
        <button onClick={send} disabled={!connected || waiting}>
          {waiting ? "응답 중..." : "보내기"}
        </button>
      </div>
    </div>
  );
}
