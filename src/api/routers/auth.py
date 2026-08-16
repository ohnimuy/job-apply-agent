"""로그인/로그아웃. 시딩된 유저 1명 + bcrypt 해시 + 서명 쿠키 (계획 문서 리스크 #6:
OAuth/CSRF 없음, 로컬호스트 전용 단계에서만 이 정도로 충분)."""

from __future__ import annotations

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select

from ...db.engine import AsyncSessionLocal
from ...db.models import User
from ..deps import get_current_user_id
from ..schemas import LoginRequest, UserOut
from ..security import SESSION_COOKIE_NAME, SESSION_MAX_AGE, create_session_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
async def login(payload: LoginRequest, response: Response) -> UserOut:
    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.email == payload.email))
        user = result.scalar_one_or_none()

    if user is None or not bcrypt.checkpw(
        payload.password.encode("utf-8"), user.password_hash.encode("utf-8")
    ):
        raise HTTPException(status_code=401, detail="이메일 또는 비밀번호가 올바르지 않습니다.")

    token = create_session_token(user.id)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_MAX_AGE,
    )
    return UserOut(id=user.id, email=user.email)


@router.get("/me", response_model=UserOut)
async def me(user_id: str = Depends(get_current_user_id)) -> UserOut:
    """현재 세션 쿠키가 유효한지 확인하고 유저 정보를 반환한다.
    프론트엔드가 앱 시작 시 이 엔드포인트를 호출해 세션을 복구한다."""
    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="사용자를 찾을 수 없습니다.")
    return UserOut(id=user.id, email=user.email)


@router.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}
