"""배치 승인 대기열 저장소.

핵심 설계 의도: Executor Agent는 "승인된" 항목만 제출합니다.
Writer Agent가 초안을 만든다고 바로 지원이 나가지 않고, 반드시
사람이 배치 단위로 한 번 승인(approve_batch)해야 Executor가 움직입니다.
개별 항목마다 검토를 강제하지는 않지만("가벼운 승인"), 사람이 전혀
개입하지 않고 제출되는 경로는 이 저장소 설계상 존재하지 않습니다.

JSON 파일 하나로 관리합니다. 원래는 "개인용 CLI 도구라 동시 실행 안 함"을
가정하고 락 없이 짰었는데, 플랫폼별 병렬 에이전트(PlatformAgent)를 도입하면서
한 프로세스 안에서 여러 스레드가 동시에 이 파일을 읽고 쓰게 됐습니다
(예: wanted 에이전트가 mark_submitted를 부르는 동시에 saramin 에이전트가
mark_failed를 부르는 상황). 그래서 모든 읽기-수정-쓰기 구간을 threading.Lock
으로 감쌌습니다. 이건 "한 프로세스 내 여러 스레드" 동시성만 해결하는 거고,
여러 프로세스를 동시에 띄우는 경우(예: cron으로 cli.py를 겹쳐 실행)까지는
보호하지 않습니다 - 그게 필요해지면 파일 락(fcntl)이나 SQLite로 바꿔야 합니다.
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
QUEUE_PATH = DATA_DIR / "queue.json"

_LOCK = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure_store() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not QUEUE_PATH.exists():
        QUEUE_PATH.write_text(json.dumps([], ensure_ascii=False, indent=2), encoding="utf-8")


def _load() -> list[dict[str, Any]]:
    """주의: 락을 잡지 않습니다. 반드시 _LOCK 안에서만 호출하세요."""
    _ensure_store()
    return json.loads(QUEUE_PATH.read_text(encoding="utf-8"))


def _save(items: list[dict[str, Any]]) -> None:
    """주의: 락을 잡지 않습니다. 반드시 _LOCK 안에서만 호출하세요."""
    _ensure_store()
    QUEUE_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def add_item(
    *,
    platform: str,
    company: str,
    job_title: str,
    jd_text: str,
    fit_score: int,
    draft_resume_summary: str,
    draft_cover_letter: str,
    apply_url: Optional[str] = None,
) -> str:
    """Writer Agent가 초안을 다 만든 뒤 호출. status는 항상 'drafted'로 시작."""
    item_id = str(uuid.uuid4())[:8]
    with _LOCK:
        items = _load()
        items.append(
            {
                "id": item_id,
                "created_at": _now(),
                "platform": platform,
                "company": company,
                "job_title": job_title,
                "jd_text": jd_text,
                "apply_url": apply_url,
                "fit_score": fit_score,
                "draft_resume_summary": draft_resume_summary,
                "draft_cover_letter": draft_cover_letter,
                "status": "drafted",
                "submitted_at": None,
                "error": None,
            }
        )
        _save(items)
    return item_id


def list_items(status: Optional[str] = None, platform: Optional[str] = None) -> list[dict[str, Any]]:
    """status/platform 둘 다 필터로 쓸 수 있습니다. PlatformAgent는 항상 platform을 넘겨서
    자기 담당 플랫폼 것만 봅니다 - 다른 에이전트 항목을 건드리지 않기 위함입니다."""
    with _LOCK:
        items = _load()
    if status is not None:
        items = [i for i in items if i["status"] == status]
    if platform is not None:
        items = [i for i in items if i["platform"] == platform]
    return items


def distinct_platforms(status: Optional[str] = None) -> list[str]:
    """현재 큐에 있는 (선택적으로 특정 status인) 항목들의 플랫폼 종류.

    병렬 오케스트레이션이 '어떤 플랫폼 에이전트를 띄워야 하는지'를 정할 때 씁니다 -
    할 일이 없는 플랫폼까지 브라우저를 띄우진 않습니다.
    """
    items = list_items(status=status)
    seen = []
    for i in items:
        if i["platform"] not in seen:
            seen.append(i["platform"])
    return seen


def approve_batch(item_ids: Optional[list[str]] = None) -> list[str]:
    """item_ids가 None이면 'drafted' 상태인 전부를 승인 (가장 흔한 '배치 승인' 사용법).

    특정 건만 승인하고 싶으면 item_ids에 리스트를 넘기면 됩니다.
    반환값: 실제로 승인 처리된 id 목록.
    """
    target_ids = set(item_ids) if item_ids is not None else None
    approved = []
    with _LOCK:
        items = _load()
        for item in items:
            if item["status"] != "drafted":
                continue
            if target_ids is not None and item["id"] not in target_ids:
                continue
            item["status"] = "approved"
            approved.append(item["id"])
        _save(items)
    return approved


def skip_items(item_ids: list[str]) -> None:
    with _LOCK:
        items = _load()
        for item in items:
            if item["id"] in item_ids and item["status"] == "drafted":
                item["status"] = "skipped"
        _save(items)


def mark_submitted(item_id: str) -> None:
    with _LOCK:
        items = _load()
        for item in items:
            if item["id"] == item_id:
                item["status"] = "submitted"
                item["submitted_at"] = _now()
        _save(items)


def mark_failed(item_id: str, error: str) -> None:
    with _LOCK:
        items = _load()
        for item in items:
            if item["id"] == item_id:
                item["status"] = "failed"
                item["error"] = error
        _save(items)
