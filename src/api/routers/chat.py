"""채팅 세션 관리 + WebSocket. cli.py를 대체하는 주 인터페이스."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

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
        while True:
            user_text = await websocket.receive_text()
            async for event in orchestrator.run_turn(
                user_id=user_id, conversation_id=session_id, user_text=user_text, graph=graph
            ):
                await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
