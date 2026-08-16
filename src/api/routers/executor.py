"""approved 항목 실제 제출 실행. dry_run 기본값은 항상 True (CLAUDE.md 4대 원칙)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ...graphs import executor_graph
from ..deps import get_current_user_id
from ..schemas import ExecutorRunRequest, ExecutorRunResponse

router = APIRouter(prefix="/executor", tags=["executor"])


@router.post("/run", response_model=ExecutorRunResponse)
async def run_executor(
    payload: ExecutorRunRequest, user_id: str = Depends(get_current_user_id)
) -> ExecutorRunResponse:
    results = await executor_graph.run_executor(
        user_id,
        platforms=payload.platforms,
        resume_file_path=payload.resume_file_path,
        dry_run=payload.dry_run,
        headless=payload.headless,
    )
    return ExecutorRunResponse(results=results)
