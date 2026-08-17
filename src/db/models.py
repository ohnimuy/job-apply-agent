"""SQLAlchemy ORM 모델.

src/queue_store.py의 data/queue.json 파일과 PROFILE_PATH 전역 파일을 대체하는
user_id 스코핑된 스키마. Stage 2에서 QueueItem.id는 LangGraph의 thread_id로도
쓰인다 (checkpointer와 QueueItem을 id로만 연결 - src/graphs/ingest_graph.py 참고).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_uuid() -> str:
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Profile(Base):
    """master_profile.md 대체. 유저당 1행, setup_profile.py와 같은 덮어쓰기 방식.

    data는 src/profile_schema.py의 CareerLedger를 model_dump(mode="json")한
    결과를 통째로 저장한다 (자유 텍스트 markdown_text 컬럼이었던 것을 구조화된
    JSON으로 교체 - 2026-08-17 이력 원장 재설계). 정규화된 여러 테이블 대신
    단일 JSON 컬럼을 쓰는 이유는 src/db/profile_repo.py 상단 docstring 참고."""

    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("user_id", name="uq_profiles_user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class QueueItem(Base):
    """queue_store.json 한 행 대체. reasoning/matched_strengths/gaps는 기존
    queue_store.add_item에는 없던 필드 - 웹 승인 UI가 근거를 보여줘야 해서 추가."""

    __tablename__ = "queue_items"

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    platform: Mapped[str] = mapped_column(String(50), index=True)
    company: Mapped[str] = mapped_column(String(255))
    job_title: Mapped[str] = mapped_column(String(255))
    jd_text: Mapped[str] = mapped_column(Text)
    apply_url: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True)
    fit_score: Mapped[int] = mapped_column()
    reasoning: Mapped[str] = mapped_column(Text, default="")
    matched_strengths: Mapped[list[str]] = mapped_column(JSON, default=list)
    gaps: Mapped[list[str]] = mapped_column(JSON, default=list)
    draft_resume_summary: Mapped[str] = mapped_column(Text, default="")
    draft_cover_letter: Mapped[str] = mapped_column(Text, default="")
    highlighted_projects: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), index=True, default="drafted")
    created_at: Mapped[datetime] = mapped_column(default=_now)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)


class CheckinState(Base):
    """"에이전트가 먼저 말을 거는" 능동적 체크인의 재알림(nagging) 쿨다운 기록.

    Profile에 컬럼을 추가하지 않고 새 테이블로 분리했다 - bootstrap.create_all()
    은 없는 테이블만 새로 만들고 있는 테이블에 컬럼을 추가(ALTER)하지 않으므로,
    기존 Profile 테이블에 컬럼을 얹으면 이미 만들어진 data/app.db에는 조용히
    반영이 안 되고 첫 접근 시 "no such column"으로 깨진다."""

    __tablename__ = "checkin_states"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    last_checkin_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)


class PlatformSession(Base):
    """실제 Playwright storage_state는 파일로 유지 (data/sessions/{user_id}/{platform}.json).
    이 테이블은 "로그인 여부"를 파일시스템 접근 없이 조회하기 위한 북키핑용."""

    __tablename__ = "platform_sessions"
    __table_args__ = (
        UniqueConstraint("user_id", "platform", name="uq_platform_sessions_user_platform"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    platform: Mapped[str] = mapped_column(String(50))
    storage_state_path: Mapped[str] = mapped_column(String(500))
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    title: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)


class Message(Base):
    """content는 Anthropic content-block 리스트를 그대로 저장한다 (요약 텍스트 아님) -
    대화를 재개해 Claude Messages API에 다시 넣을 때 tool_use/tool_result 페어링이
    정확해야 하기 때문."""

    __tablename__ = "messages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_uuid)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[str] = mapped_column(String(20))
    content: Mapped[Any] = mapped_column(JSON)
    tool_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    tool_call_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)
