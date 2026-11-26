"""로그인/로그아웃. 시딩된 유저 1명 + bcrypt 해시 + 서명 쿠키 (계획 문서 리스크 #6:
OAuth/CSRF 없음, 로컬호스트 전용 단계에서만 이 정도로 충분)."""

from __future__ import annotations

import bcrypt
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...db import profile_repo
from ...db.engine import AsyncSessionLocal
from ...db.models import User
from ...profile_schema import CareerLedger
from ..deps import get_current_user_id
from ..schemas import LoginRequest, RegisterRequest, UserOut
from ..security import SESSION_COOKIE_NAME, SESSION_MAX_AGE, create_session_token

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut)
async def register(payload: RegisterRequest, response: Response) -> UserOut:
    """자체 회원가입. 시딩 유저(bootstrap.seed_user())와 별개로 누구나 새
    계정을 만들 수 있게 한다 - 로컬호스트 전용 단계라 이메일 인증/레이트리밋은
    없다 (CLAUDE.md "알려진 한계" 참고).

    비밀번호 검증은 Pydantic Field 제약이 아니라 여기서 직접 한다 - Field
    제약 위반 시 FastAPI가 detail을 리스트로 반환하는데, client.ts의
    request()는 detail이 문자열이라고 가정하고 그대로 Error 메시지로 쓴다.
    기존 401/404들과 같은 HTTPException(status, detail=문자열) 패턴을
    맞춘다."""
    email = payload.email.strip()
    if not email or not payload.password:
        raise HTTPException(status_code=400, detail="이메일과 비밀번호를 입력해주세요.")
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="비밀번호는 8자 이상이어야 합니다.")

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.email == email))
        if result.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다.")

        password_hash = bcrypt.hashpw(payload.password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
        user = User(email=email, password_hash=password_hash)
        session.add(user)
        try:
            await session.commit()
        except IntegrityError:
            # 중복 확인과 insert 사이의 레이스 - 동시에 같은 이메일로 가입 시도한 경우
            raise HTTPException(status_code=409, detail="이미 가입된 이메일입니다.")

    name = (payload.name or "").strip()
    if name:
        # 가입 폼에서 미리 받은 이름을 원장에 바로 채워둔다 - 나머지(경력 등)는
        # maybe_onboard()가 자동으로 시작하는 채팅 인터뷰가 채운다. 인터뷰
        # 마지막 단계(profile_interview._organize())가 기존 원장을 덮어쓰지
        # 않고 병합하도록 되어 있어서 이 값이 그대로 유지된다.
        ledger = CareerLedger.model_validate({"contact": {"name": name, "email": email}})
        profile_repo.save_ledger(user.id, ledger)

    token = create_session_token(user.id)
    response.set_cookie(
        SESSION_COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        max_age=SESSION_MAX_AGE,
    )
    return UserOut(id=user.id, email=user.email)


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
