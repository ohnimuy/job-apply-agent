"""채팅 세션 관리 + WebSocket. cli.py를 대체하는 주 인터페이스."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, UploadFile, WebSocket, WebSocketDisconnect

from ... import resume_ingest
from ...chat import orchestrator
from ...db import chat_repo
from ..deps import get_current_user_id
from ..security import SESSION_COOKIE_NAME, verify_session_token

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/sessions")
async def create_session(user_id: str = Depends(get_current_user_id)) -> dict:
    conversation_id = chat_repo.create_conversation(user_id)
    return {"id": conversation_id}


@router.get("/sessions")
async def list_sessions(user_id: str = Depends(get_current_user_id)) -> list[dict]:
    return chat_repo.list_conversations(user_id)


_EXTRACTION_FAILED_NOTE = (
    "(이 파일에서 텍스트를 추출하지 못했습니다 - 스캔된 이미지 PDF이거나, 지원하지 "
    "않는 파일 형식이거나, 내용이 비어 있을 수 있습니다. update_profile_freeform을 "
    "호출하지 말고, 사용자에게 이 사실을 자연스럽게 알려주고 텍스트를 선택/복사할 수 "
    "있는 형식으로 다시 시도해보라고 안내하세요.)"
)


@router.post("/attachments")
async def extract_attachment_text(
    file: UploadFile = File(...), user_id: str = Depends(get_current_user_id)
) -> dict:
    """채팅에 첨부할 파일(이력서 등)에서 텍스트만 뽑아 돌려준다 - DB에 아무것도
    저장하지 않는다. 이 텍스트를 실제로 프로필에 반영할지는 사용자가 메시지를
    보내야 결정된다 (프론트가 [첨부 파일: ...] 형태로 채팅 메시지에 접어
    넣고, Claude가 update_profile_freeform을 호출하는 기존 경로를 그대로 탄다).

    추출이 실패하거나(지원 안 하는 확장자) 결과가 비어있어도(스캔 이미지 PDF 등)
    이 엔드포인트는 에러를 던지지 않는다 - 대신 그 사실을 설명하는 안내 문구를
    text로 채워서 돌려준다. 그러면 이 문구가 그대로 채팅 메시지에 실려 Claude에게
    전달되고, Claude가 사용자에게 자연스럽게 설명하게 된다 ("결국 LLM한테 보내야
    하는데 왜 백엔드가 중간에서 막냐" - 처음엔 여기서 422로 막았다가 사용자
    피드백을 받고 이렇게 바꿨다. REST 레이어가 자체적으로 실패를 판단해서
    사용자에게 딱딱한 에러를 보여주는 대신, 판단과 설명 둘 다 채팅/LLM에게
    맡긴다).

    PDF에서 pypdf가 텍스트를 못 찾으면(스캔 이미지 PDF 등) 바로 실패 문구로
    넘어가지 않고 resume_ingest.extract_pdf_text_via_claude()로 한 번 더
    시도한다 - "pypdf는 못 읽는데 Claude는 읽던데?"라는 실사용 피드백을 받고
    추가함."""
    raw_bytes = await file.read()
    suffix = Path(file.filename or "attachment").suffix or ".txt"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(raw_bytes)
        tmp_path = tmp.name
    try:
        text = resume_ingest.extract_resume_text_from_file(tmp_path)
    except ValueError:
        text = ""
    finally:
        os.unlink(tmp_path)

    if not text.strip() and suffix.lower() == ".pdf":
        try:
            text = await resume_ingest.extract_pdf_text_via_claude(raw_bytes)
        except Exception:  # noqa: BLE001 - API 실패는 아래 공통 안내 문구로 흡수
            text = ""

    if not text.strip():
        text = _EXTRACTION_FAILED_NOTE
    return {"filename": file.filename or "attachment", "text": text}


async def _authenticate_websocket(websocket: WebSocket) -> Optional[str]:
    token = websocket.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    return verify_session_token(token)


@router.websocket("/ws/{session_id}")
async def chat_ws(websocket: WebSocket, session_id: str) -> None:
    user_id = await _authenticate_websocket(websocket)
    if not user_id:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    graph = websocket.app.state.ingest_graph

    try:
        async for event in orchestrator.maybe_checkin(
            user_id=user_id, conversation_id=session_id, graph=graph
        ):
            await websocket.send_json(event)
        async for event in orchestrator.maybe_onboard(
            user_id=user_id, conversation_id=session_id, graph=graph
        ):
            await websocket.send_json(event)

        while True:
            user_text = await websocket.receive_text()
            async for event in orchestrator.run_turn(
                user_id=user_id, conversation_id=session_id, user_text=user_text, graph=graph
            ):
                await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
