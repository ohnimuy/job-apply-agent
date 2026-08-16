"""스키마 생성 + 단일 유저 시딩.

create_all()만 쓰고 마이그레이션(alembic)은 이번 단계에서 다루지 않는다 - 스키마가
Stage 1~4를 거치며 계속 바뀔 수 있어서, 안정된 뒤에 도입하는 게 낫다고 판단했다
(스키마가 바뀌면 ./data/app.db를 지우고 다시 만들어야 할 수 있음).
"""

from __future__ import annotations

import os

import bcrypt

from src.db.engine import SessionLocal, engine
from src.db.models import Base, User


def create_all() -> None:
    Base.metadata.create_all(bind=engine)


def seed_user() -> str:
    """SEED_USER_EMAIL/SEED_USER_PASSWORD로 단일 유저를 시딩하고 id를 반환한다.
    이미 있으면 새로 만들지 않고 기존 id를 반환한다 (지금은 사용자 본인 한 명만
    쓰지만, 스키마는 나중에 여러 유저를 추가해도 되게 되어 있다)."""

    email = os.environ.get("SEED_USER_EMAIL", "me@local")
    password = os.environ.get("SEED_USER_PASSWORD", "changeme")

    with SessionLocal() as session:
        user = session.query(User).filter(User.email == email).one_or_none()
        if user is not None:
            return user.id
        password_hash = bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user = User(email=email, password_hash=password_hash)
        session.add(user)
        session.commit()
        return user.id
