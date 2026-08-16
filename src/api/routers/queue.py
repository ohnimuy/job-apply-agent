"""큐 항목 CRUD + JD 인입 + 승인/스킵.

승인/스킵은 절대 상태를 직접 바꾸지 않고, 항상 src/graphs/ingest_graph.py의
resume_ingest()를 거친다 - 배치 승인 게이트가 checkpoint resume 한 곳에서만
지켜지도록 하는 설계(계획 문서 "핵심 설계 결정")를 API 레이어에서도 그대로
따른다.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from ...db import queue_repo
from ...graphs import ingest_graph
from ..deps import get_current_user_id
from ..schemas import AddJDRequest, ApproveBatchRequest, ApproveBatchResponse, QueueItemOut

router = APIRouter(prefix="/queue", tags=["queue"])


def _get_item_or_404(item_id: str, user_id: str) -> dict:
    item = queue_repo.get_item(item_id)
    if item is None or item["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없습니다.")
    return item


@router.get("", response_model=list[QueueItemOut])
async def list_queue(
    status: Optional[str] = None,
    platform: Optional[str] = None,
    user_id: str = Depends(get_current_user_id),
) -> list[dict]:
    return queue_repo.list_items(user_id, status=status, platform=platform)


@router.get("/{item_id}", response_model=QueueItemOut)
async def get_queue_item(item_id: str, user_id: str = Depends(get_current_user_id)) -> dict:
    return _get_item_or_404(item_id, user_id)


@router.post("/jd", response_model=QueueItemOut)
async def add_jd(
    payload: AddJDRequest, request: Request, user_id: str = Depends(get_current_user_id)
) -> dict:
    if not payload.url and not payload.raw_text:
        raise HTTPException(status_code=400, detail="url 또는 raw_text 중 하나는 있어야 합니다.")

    jd_input = {
        k: v
        for k, v in {
            "url": payload.url,
            "raw_text": payload.raw_text,
            "platform_hint": payload.platform_hint,
        }.items()
        if v is not None
    }

    graph = request.app.state.ingest_graph
    item_id = await ingest_graph.start_ingest(graph, user_id, jd_input)
    return _get_item_or_404(item_id, user_id)


@router.post("/jd/image", response_model=QueueItemOut)
async def add_jd_image(
    request: Request,
    image: UploadFile = File(...),
    platform_hint: Optional[str] = Form(None),
    user_id: str = Depends(get_current_user_id),
) -> dict:
    suffix = Path(image.filename or "upload.png").suffix or ".png"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(await image.read())
        tmp_path = tmp.name

    try:
        jd_input = {"image_path": tmp_path}
        if platform_hint:
            jd_input["platform_hint"] = platform_hint

        graph = request.app.state.ingest_graph
        item_id = await ingest_graph.start_ingest(graph, user_id, jd_input)
    finally:
        os.unlink(tmp_path)

    return _get_item_or_404(item_id, user_id)


@router.post("/{item_id}/approve", response_model=QueueItemOut)
async def approve_item(
    item_id: str, request: Request, user_id: str = Depends(get_current_user_id)
) -> dict:
    item = _get_item_or_404(item_id, user_id)
    if item["status"] != "drafted":
        raise HTTPException(status_code=409, detail=f"drafted 상태가 아닙니다 (현재: {item['status']}).")

    graph = request.app.state.ingest_graph
    await ingest_graph.resume_ingest(graph, item_id, "approved")
    return _get_item_or_404(item_id, user_id)


@router.post("/approve-batch", response_model=ApproveBatchResponse)
async def approve_batch(
    payload: ApproveBatchRequest, request: Request, user_id: str = Depends(get_current_user_id)
) -> ApproveBatchResponse:
    if payload.ids:
        candidates = [queue_repo.get_item(iid) for iid in payload.ids]
        target_ids = [
            c["id"] for c in candidates if c and c["user_id"] == user_id and c["status"] == "drafted"
        ]
    else:
        target_ids = [item["id"] for item in queue_repo.list_items(user_id, status="drafted")]

    graph = request.app.state.ingest_graph
    await asyncio.gather(*[ingest_graph.resume_ingest(graph, iid, "approved") for iid in target_ids])
    return ApproveBatchResponse(approved=target_ids)


@router.post("/{item_id}/skip", response_model=QueueItemOut)
async def skip_item(
    item_id: str, request: Request, user_id: str = Depends(get_current_user_id)
) -> dict:
    item = _get_item_or_404(item_id, user_id)
    if item["status"] != "drafted":
        raise HTTPException(status_code=409, detail=f"drafted 상태가 아닙니다 (현재: {item['status']}).")

    graph = request.app.state.ingest_graph
    await ingest_graph.resume_ingest(graph, item_id, "skipped")
    return _get_item_or_404(item_id, user_id)


@router.get("/{item_id}/screenshots/{filename}")
async def get_screenshot(
    item_id: str, filename: str, user_id: str = Depends(get_current_user_id)
) -> FileResponse:
    _get_item_or_404(item_id, user_id)  # 이 유저 소유 항목인지만 확인, 내용은 안 씀

    if "/" in filename or "\\" in filename or ".." in filename:
        raise HTTPException(status_code=400, detail="잘못된 파일명입니다.")

    data_dir = Path(os.environ.get("DATA_DIR", "./data"))
    path = data_dir / "screenshots" / user_id / filename
    if not path.exists():
        raise HTTPException(status_code=404, detail="스크린샷을 찾을 수 없습니다.")
    return FileResponse(str(path))
