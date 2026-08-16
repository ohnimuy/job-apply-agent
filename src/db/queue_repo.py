"""QueueItem을 다루는 DB 레이어. src/queue_store.py(JSON 파일)를 대체.

같은 함수 시그니처에 user_id를 추가했다. approve_batch()가 의도적으로 없다 -
승인은 오직 Stage 2의 checkpoint resume(src/graphs/ingest_graph.py)을 통해서만
일어나야, "drafted -> approved 전이는 사람의 명시적 승인으로만" 원칙이 한 곳에서만
지켜진다. 여기서는 mark_approved()만 제공하고, 이건 checkpoint resume 노드가
호출하는 내부 함수로만 쓰여야 한다.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from src.db.engine import SessionLocal
from src.db.models import QueueItem


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _serialize(item: QueueItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "user_id": item.user_id,
        "platform": item.platform,
        "company": item.company,
        "job_title": item.job_title,
        "jd_text": item.jd_text,
        "apply_url": item.apply_url,
        "fit_score": item.fit_score,
        "reasoning": item.reasoning,
        "matched_strengths": item.matched_strengths,
        "gaps": item.gaps,
        "draft_resume_summary": item.draft_resume_summary,
        "draft_cover_letter": item.draft_cover_letter,
        "highlighted_projects": item.highlighted_projects,
        "status": item.status,
        "created_at": item.created_at.isoformat(),
        "submitted_at": item.submitted_at.isoformat() if item.submitted_at else None,
        "error": item.error,
    }


def add_item(
    *,
    id: str,
    user_id: str,
    platform: str,
    company: str,
    job_title: str,
    jd_text: str,
    fit_score: int,
    draft_resume_summary: str,
    draft_cover_letter: str,
    reasoning: str = "",
    matched_strengths: Optional[list[str]] = None,
    gaps: Optional[list[str]] = None,
    highlighted_projects: Optional[list[str]] = None,
    apply_url: Optional[str] = None,
    status: str = "drafted",
) -> str:
    with SessionLocal() as session:
        item = QueueItem(
            id=id,
            user_id=user_id,
            platform=platform,
            company=company,
            job_title=job_title,
            jd_text=jd_text,
            apply_url=apply_url,
            fit_score=fit_score,
            reasoning=reasoning,
            matched_strengths=matched_strengths or [],
            gaps=gaps or [],
            draft_resume_summary=draft_resume_summary,
            draft_cover_letter=draft_cover_letter,
            highlighted_projects=highlighted_projects or [],
            status=status,
        )
        session.add(item)
        session.commit()
        return item.id


def get_item(item_id: str) -> Optional[dict[str, Any]]:
    with SessionLocal() as session:
        item = session.get(QueueItem, item_id)
        return _serialize(item) if item else None


def list_items(
    user_id: str, status: Optional[str] = None, platform: Optional[str] = None
) -> list[dict[str, Any]]:
    with SessionLocal() as session:
        query = session.query(QueueItem).filter(QueueItem.user_id == user_id)
        if status is not None:
            query = query.filter(QueueItem.status == status)
        if platform is not None:
            query = query.filter(QueueItem.platform == platform)
        query = query.order_by(QueueItem.created_at)
        return [_serialize(item) for item in query.all()]


def distinct_platforms(user_id: str, status: Optional[str] = None) -> list[str]:
    platforms: list[str] = []
    for item in list_items(user_id, status=status):
        if item["platform"] not in platforms:
            platforms.append(item["platform"])
    return platforms


def mark_approved(item_id: str) -> None:
    with SessionLocal() as session:
        item = session.get(QueueItem, item_id)
        if item is not None:
            item.status = "approved"
            session.commit()


def skip_items(user_id: str, item_ids: list[str]) -> None:
    with SessionLocal() as session:
        query = session.query(QueueItem).filter(
            QueueItem.user_id == user_id,
            QueueItem.id.in_(item_ids),
            QueueItem.status == "drafted",
        )
        for item in query.all():
            item.status = "skipped"
        session.commit()


def mark_submitted(item_id: str) -> None:
    with SessionLocal() as session:
        item = session.get(QueueItem, item_id)
        if item is not None:
            item.status = "submitted"
            item.submitted_at = _now()
            session.commit()


def mark_failed(item_id: str, error: str) -> None:
    with SessionLocal() as session:
        item = session.get(QueueItem, item_id)
        if item is not None:
            item.status = "failed"
            item.error = error
            session.commit()
