"""대화(세션)와 메시지 영속화 - 사용자가 원한 "세션별 이력 메모리"의 실체.

content는 Anthropic content-block 리스트를 그대로 저장한다 (요약 텍스트가 아님) -
대화를 재개해 Claude Messages API에 다시 넣을 때 tool_use/tool_result 페어링이
정확해야 하기 때문. Stage 4의 채팅 오케스트레이터가 이 모듈을 통해 매 턴을
영속화한다.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from src.db.engine import SessionLocal
from src.db.models import Conversation, Message


def _now() -> datetime:
    return datetime.now(timezone.utc)


def create_conversation(user_id: str, title: Optional[str] = None) -> str:
    with SessionLocal() as session:
        conversation = Conversation(user_id=user_id, title=title)
        session.add(conversation)
        session.commit()
        return conversation.id


def list_conversations(user_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = (
            session.query(Conversation)
            .filter(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
            .all()
        )
        return [
            {
                "id": c.id,
                "title": c.title,
                "created_at": c.created_at.isoformat(),
                "updated_at": c.updated_at.isoformat(),
            }
            for c in rows
        ]


def append_message(
    conversation_id: str,
    role: str,
    content: Any,
    tool_name: Optional[str] = None,
    tool_call_id: Optional[str] = None,
) -> str:
    with SessionLocal() as session:
        message = Message(
            conversation_id=conversation_id,
            role=role,
            content=content,
            tool_name=tool_name,
            tool_call_id=tool_call_id,
        )
        session.add(message)
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = _now()
        session.commit()
        return message.id


def load_history(conversation_id: str) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        rows = (
            session.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
            .all()
        )
        return [{"role": m.role, "content": m.content} for m in rows]
