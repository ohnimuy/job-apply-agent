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

동시 실행 검증: 4개 플랫폼에 각각 1초짜리 sleep을 넣고 ainvoke()로 재봤을 때
총 소요시간이 ~1초였다 (4초가 아니라) - sync 노드가 ainvoke() 아래에서도 진짜
동시 실행됨을 재확인했다 (src/graph.py의 원래 검증과 같은 방식).
"""

from __future__ import annotations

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
    out = await app.ainvoke(
        {
            "user_id": user_id,
            "platforms": platforms,
            "resume_file_path": resume_file_path,
            "dry_run": dry_run,
            "headless": headless,
            "results": [],
        }
    )
    return out.get("results", [])
