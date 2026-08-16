"""마스터 프로필 조회/수정 (raw markdown 편집 - 채팅 인터뷰는 Stage 4)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ...db import profile_repo
from ..deps import get_current_user_id
from ..schemas import ProfileOut, ProfileUpdateRequest

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=ProfileOut)
async def get_profile(user_id: str = Depends(get_current_user_id)) -> ProfileOut:
    # get_profile_text_raw는 검증 없이 그대로 반환 - 아직 200자 미만이어도
    # 편집 화면에는 지금까지 쓴 내용을 보여줘야 하기 때문 (get_profile_text()의
    # 가드는 실제 JD 분석 시점에만 적용됨).
    return ProfileOut(markdown_text=profile_repo.get_profile_text_raw(user_id))


@router.put("", response_model=ProfileOut)
async def update_profile(
    payload: ProfileUpdateRequest, user_id: str = Depends(get_current_user_id)
) -> ProfileOut:
    profile_repo.save_profile(user_id, payload.markdown_text)
    return ProfileOut(markdown_text=payload.markdown_text)
