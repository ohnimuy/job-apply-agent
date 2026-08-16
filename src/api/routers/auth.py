"""로그인/로그아웃. 시딩된 유저 1명 + bcrypt 해시 + 서명 쿠키 (계획 문서 리스크 #6:
OAuth/CSRF 없음, 로컬호스트 전용 단계에서만 이 정도로 충분)."""

from __future__ import annotations

import bcrypt
from fastapi import APIRouter, HTTPException, Response
from sqlalchemy import select

from ...db.engine import AsyncSessionLocal
from ...db.models import User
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


@router.post("/logout")
async def logout(response: Response) -> dict:
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}
