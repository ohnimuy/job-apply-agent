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


def get_profile_text_raw(user_id: str) -> str:
    """검증 없이 그대로 읽는다 - 웹 UI의 프로필 편집 화면처럼, 아직 200자
    미만이라도 지금까지 쓴 내용을 보여줘야 하는 경우에 쓴다. 실제 JD 분석에는
    반드시 get_profile_text()(가드 있는 버전)를 써야 한다."""
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        return profile.markdown_text if profile else ""


def save_profile(user_id: str, markdown_text: str) -> None:
    with SessionLocal() as session:
        profile = session.query(Profile).filter(Profile.user_id == user_id).one_or_none()
        if profile is None:
            session.add(Profile(user_id=user_id, markdown_text=markdown_text))
        else:
            profile.markdown_text = markdown_text
        session.commit()
