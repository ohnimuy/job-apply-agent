"""이력 원장(career ledger) 조회/수정/이력서 파일 가져오기.

GET은 프론트엔드 원장 뷰어(frontend/src/components/ProfilePanel.tsx)가 쓴다 -
읽기 전용, rendered_text + gaps까지 함께 내려준다. PUT은 구조만 원장 스키마에
맞춰 유지해둔 것으로, 이번 재설계에서는 이 라우트를 호출하는 프론트 코드를
만들지 않는다 (원장 수정은 계속 채팅으로만) - 나중에 편집 UI가 생기면 바로
쓸 수 있게 남겨둔다.

import-resume(파일 업로드)는 이력서 URL 가져오기(src/chat/tools.py의
import_resume_from_url 채팅 툴)와 별개 경로다 - 파일은 WebSocket 채팅 텍스트
채널에 안 맞아서 REST로 처리한다. src/api/routers/queue.py의 add_jd_image와
같은 임시파일 패턴(UploadFile → tempfile → 처리 → finally에서 os.unlink)을
쓴다. 텍스트 추출 이후는 src/chat/profile_interview.py의 merge_freeform()을
그대로 재사용 - 새 병합 로직 없음."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from ... import resume_ingest
from ...chat import profile_interview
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


@router.post("/import-resume", response_model=ProfileOut)
async def import_resume_file(
    file: UploadFile = File(...), user_id: str = Depends(get_current_user_id)
) -> ProfileOut:
    suffix = Path(file.filename or "resume").suffix or ".txt"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await file.read())
        tmp_path = tmp.name
    try:
        text = resume_ingest.extract_resume_text_from_file(tmp_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    finally:
        os.unlink(tmp_path)

    await profile_interview.merge_freeform(user_id, text)
    ledger = profile_repo.get_ledger(user_id)
    return ProfileOut(
        ledger=ledger, rendered_text=render_ledger_as_text(ledger), gaps=find_ledger_gaps(ledger)
    )
