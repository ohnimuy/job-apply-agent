"""이력 원장(career ledger) 조회/수정.

GET은 프론트엔드 원장 뷰어(frontend/src/components/ProfilePanel.tsx)가 쓴다 -
읽기 전용, rendered_text + gaps까지 함께 내려준다. PUT은 구조만 원장 스키마에
맞춰 유지해둔 것으로, 이번 재설계에서는 이 라우트를 호출하는 프론트 코드를
만들지 않는다 (원장 수정은 계속 채팅으로만) - 나중에 편집 UI가 생기면 바로
쓸 수 있게 남겨둔다.

이력서 파일 업로드는 여기 없다 - src/api/routers/chat.py의 POST
/chat/attachments(텍스트 추출 전용, 병합은 안 함)로 옮겨갔다. 처음엔 이
라우터에 "업로드하면 바로 병합"하는 /profile/import-resume이 있었는데,
텍스트 추출이 사실상 실패(빈 문자열)해도 "성공"으로 보여서 반영이 안 되는
버그가 실사용 중 발견됐고, 사용자가 "파일도 결국 채팅으로 LLM한테 가야
하니 클립 아이콘으로 옮기자"고 제안해서 채팅 첨부 방식으로 교체했다 -
자세한 내용은 src/api/routers/chat.py 참고."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ...db import profile_repo
from ...profile_schema import find_ledger_gaps, render_ledger_as_text
from ..deps import get_current_user_id
from ..schemas import ProfileOut, ProfileUpdateRequest

router = APIRouter(prefix="/profile", tags=["profile"])


@router.get("", response_model=ProfileOut)
async def get_profile(user_id: str = Depends(get_current_user_id)) -> ProfileOut:
    ledger = profile_repo.get_ledger(user_id)
    return ProfileOut(
        ledger=ledger, rendered_text=render_ledger_as_text(ledger), gaps=find_ledger_gaps(ledger)
    )


@router.put("", response_model=ProfileOut)
async def update_profile(
    payload: ProfileUpdateRequest, user_id: str = Depends(get_current_user_id)
) -> ProfileOut:
    profile_repo.save_ledger(user_id, payload.ledger)
    return ProfileOut(
        ledger=payload.ledger,
        rendered_text=render_ledger_as_text(payload.ledger),
        gaps=find_ledger_gaps(payload.ledger),
    )
