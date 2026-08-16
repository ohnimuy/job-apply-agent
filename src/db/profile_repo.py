"""사용자별 마스터 프로필 저장. src/agents/writer.py의 전역 PROFILE_PATH 파일을 대체.

writer._load_profile_text()가 갖고 있던 ">200자" 가드(매칭 품질 저하 방지)를
여기서도 그대로 유지한다.
"""

from __future__ import annotations

from src.db.engine import SessionLocal
from src.db.models import Profile

_MIN_LENGTH = 200


def get_profile_text(user_id: str) -> str:
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        text = profile.markdown_text.strip() if profile else ""

    if not text:
        raise FileNotFoundError(
            "마스터 프로필이 없습니다. 먼저 프로필을 작성해주세요 "
            "(cli.py setup-profile 또는 채팅 인터뷰)."
        )
    if len(text) < _MIN_LENGTH:
        raise ValueError(
            f"마스터 프로필이 너무 짧습니다 ({len(text)}자) - 매칭 품질이 떨어질 수 있어 "
            f"최소 {_MIN_LENGTH}자 이상을 권장합니다."
        )
    return text


def save_profile(user_id: str, markdown_text: str) -> None:
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        if profile is None:
            session.add(Profile(user_id=user_id, markdown_text=markdown_text))
        else:
            profile.markdown_text = markdown_text
        session.commit()
