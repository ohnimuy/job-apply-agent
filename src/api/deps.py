"""FastAPI 의존성. get_current_user_id()가 사실상 모든 라우터가 쓰는 인증
게이트다 - 쿠키가 없거나 서명이 무효하면 401.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

from ..db.engine import AsyncSessionLocal
from ..db.models import User
from .security import SESSION_COOKIE_NAME, verify_session_token


async def get_current_user_id(request: Request) -> str:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    user_id = verify_session_token(token)
    if not user_id:
        raise HTTPException(status_code=401, detail="세션이 유효하지 않거나 만료되었습니다.")

    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="사용자를 찾을 수 없습니다.")

    return user_id
