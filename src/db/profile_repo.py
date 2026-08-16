"""사용자별 이력 원장(career ledger) 저장. src/agents/writer.py의 전역 PROFILE_PATH
파일을 대체.

2026-08-17 이력 원장 재설계 전에는 Profile.markdown_text(자유 텍스트)를 그대로
읽고 썼다. 지금은 src/profile_schema.py의 CareerLedger(구조화 Pydantic 모델)를
Profile.data(JSON 컬럼)에 저장한다 - 정규화된 여러 SQL 테이블 대신 단일 JSON
컬럼을 쓰는 이유: 사용자 1명, 쓰기 빈도 낮음, 갭 탐지/JD 매칭 로직은 어차피
파이썬에서 전체 객체를 읽어 순회하면 되므로 FK/CRUD 복잡도를 감당할 실익이
없다 (QueueItem.matched_strengths/gaps/highlighted_projects가 이미 같은 JSON
컬럼 패턴을 쓰고 있음). JSON 컬럼이라 CareerLedger에 필드가 추가돼도
model_validate가 없는 키를 기본값으로 채우므로 마이그레이션이 필요 없다.

get_profile_text()가 갖고 있던 ">200자" 가드는 is_ledger_effectively_empty()로
대체했다 - render_ledger_as_text()가 결정론적 템플릿이라 헤더/라벨만으로도
200자를 넘기기 때문에 글자수 기준 자체가 무의미해졌다.
"""

from __future__ import annotations

from src.db.engine import SessionLocal
from src.db.models import Profile
from src.profile_schema import CareerLedger, is_ledger_effectively_empty, render_ledger_as_text


def get_ledger(user_id: str) -> CareerLedger:
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        data = profile.data if profile else None
    return CareerLedger.model_validate(data or {})


def get_profile_text(user_id: str) -> str:
    """Writer Agent(src/agents/writer.py)가 JD 매칭에 쓰는 텍스트. 원장이
    실질적으로 비어있으면(작성 전) 에러를 던진다 - 실제 JD 분석 시점에만
    적용되는 가드이고, get_ledger()는 이 가드 없이 항상 값을 반환한다."""
    ledger = get_ledger(user_id)
    if is_ledger_effectively_empty(ledger):
        raise FileNotFoundError(
            "마스터 프로필이 없습니다. 먼저 프로필을 작성해주세요 "
            "(cli.py setup-profile 또는 채팅 인터뷰)."
        )
    return render_ledger_as_text(ledger)


def save_ledger(user_id: str, ledger: CareerLedger) -> None:
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        payload = ledger.model_dump(mode="json")
        if profile is None:
            session.add(Profile(user_id=user_id, data=payload))
        else:
            profile.data = payload
        session.commit()
