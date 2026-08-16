"""승인된(approved) 항목을 실제로 제출하는 그래프 (플랫폼별 병렬 에이전트).

src/graph.py(이전 설계)의 executor 절반을 그대로 이식한 것 - 로직은 바뀌지
않았고, queue_store(JSON 파일) 대신 src/db/queue_repo.py(user_id 스코핑된
DB)를 쓰도록 데이터 소스만 바뀌었다.

설계: 플랫폼 하나 = 에이전트 하나 = PlatformAgent 인스턴스 하나. 큐에
approved 상태로 남아있는 항목들을 훑어서, 항목이 있는 플랫폼마다 LangGraph의
Send()로 "run_platform" 노드를 하나씩 병렬로 띄운다.

이 그래프는 (ingest_graph와 달리) checkpointer가 필요 없다 - 멈추지 않고
끝까지 실행되는 그래프다. "배치 승인"과 "실제 제출"은 여전히 분리된 두
액션이며(오늘의 approve-batch/run-executor 2단계 흐름과 동일), 배치 승인이
자동으로 이 그래프를 트리거하지 않는다.

동시 실행 검증 (및 정정): Stage 2에서 독립 스크립트(`asyncio.run()` 최상위)로
쟀을 때는 sync Playwright 노드가 `ainvoke()` 아래에서도 문제없이, 그리고 병렬로
동작하는 것처럼 보였다 (4개 플랫폼 1초 sleep이 ~1초). 하지만 실제 uvicorn/FastAPI
이벤트 루프 안에서 WebSocket 요청으로 이 그래프를 트리거해보니
`playwright._impl._errors.Error: It looks like you are using Playwright Sync
API inside the asyncio loop`가 실제로 발생했다 - LangGraph가 sync 노드를
스레드풀로 내보내는 방식이 호출 컨텍스트(독립 스크립트 vs 이미 떠 있는 이벤트
루프)에 따라 달라지는 것으로 보인다. 계획 문서가 미리 준비해둔 폴백대로,
`run_executor()`가 `app.ainvoke()`를 직접 쓰는 대신 `asyncio.to_thread()`로
동기 `app.invoke()` 전체를 완전히 분리된 스레드에서 돌리도록 바꿨다 - 이미
`executor.start_login()`/`confirm_login()`이 `asyncio.to_thread`로 감싸져서
문제없이 동작하는 것과 같은 패턴이다. 그래프 노드 코드(`_run_platform_node`
등) 자체는 무수정이고, sync `invoke()`도 Send() 팬아웃 시 스레드풀을 쓰므로
플랫폼별 병렬성은 그대로 유지된다 (아래에서 재검증).
"""

from __future__ import annotations

import asyncio
import operator
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import Send

from ..agents.platform_agent import PlatformAgent
from ..db import queue_repo


class MultiPlatformState(TypedDict, total=False):
    user_id: str
    platforms: Optional[list[str]]  # 명시적으로 주면 그 플랫폼들만, None이면 큐에서 자동 감지
    resume_file_path: Optional[str]
    dry_run: bool
    headless: bool
    results: Annotated[list[dict], operator.add]  # 병렬 브랜치들이 각자 추가 -> 자동 합쳐짐


def _run_platform_node(state: dict) -> dict:
    platform = state["platform"]
    agent = PlatformAgent(platform, user_id=state["user_id"])
    cycle_result = agent.run_cycle(
        resume_file_path=state.get("resume_file_path"),
        dry_run=state.get("dry_run", True),
        headless=state.get("headless", True),
    )
    return {
        "results": [
            {
                "platform": platform,
                "processed": cycle_result.processed,
                "succeeded": cycle_result.succeeded,
                "failed": cycle_result.failed,
                "details": cycle_result.details,
            }
        ]
    }


def _route_to_platforms(state: MultiPlatformState):
    platforms = state.get("platforms") or queue_repo.distinct_platforms(
        state["user_id"], status="approved"
    )
    if not platforms:
        return END  # 승인된 항목이 있는 플랫폼이 하나도 없으면 아무 에이전트도 안 띄움
    return [Send("run_platform", {**state, "platform": p}) for p in platforms]


def build_executor_graph():
    graph = StateGraph(MultiPlatformState)
    graph.add_node("run_platform", _run_platform_node)
    graph.set_conditional_entry_point(_route_to_platforms)
    graph.add_edge("run_platform", END)
    return graph.compile()


async def run_executor(
    user_id: str,
    platforms: Optional[list[str]] = None,
    resume_file_path: Optional[str] = None,
    dry_run: bool = True,
    headless: bool = True,
) -> list[dict]:
    """approved 항목이 있는 플랫폼마다 PlatformAgent를 병렬로 띄워 처리.

    platforms를 안 주면 큐에 approved로 남아있는 항목들의 플랫폼을 자동으로
    찾아서, 그 플랫폼들에 대해서만 에이전트를 띄운다 (할 일 없는 플랫폼은
    브라우저조차 안 띄움). 반환값은 플랫폼별 사이클 결과 리스트다.
    """
    app = build_executor_graph()

    def _invoke_sync() -> dict:
        return app.invoke(
            {
                "user_id": user_id,
                "platforms": platforms,
                "resume_file_path": resume_file_path,
                "dry_run": dry_run,
                "headless": headless,
                "results": [],
            }
        )

    out = await asyncio.to_thread(_invoke_sync)
    return out.get("results", [])
