"""LangGraph 오케스트레이션.

설계 노트 (왜 interrupt()를 안 썼는지):
LangGraph는 그래프를 일시정지시키고 나중에 재개하는 interrupt/checkpointer
기능이 있습니다. 처음엔 "Writer 노드 -> 배치 승인 대기(interrupt) -> Executor
노드"를 하나의 그래프로 표현하려고 했는데, 이 도구는 하루 종일 켜져 있는
서버가 아니라 사용자가 그때그때 CLI로 실행하는 프로그램입니다. JD 하나를
넣고(add-jd), 몇 시간~며칠 뒤에 몰아서 승인하고(approve-batch), 그 다음에
제출을 돌리는(run-executor) 식이라 "그래프 하나가 며칠간 멈춰 있다가 재개"
되는 모델보다는, 각 단계를 독립적인 그래프 실행 + 공유 파일 상태
(data/queue.json)로 연결하는 게 훨씬 단순하고 디버깅하기 쉽습니다.
그래서 그래프를 두 개로 나눴습니다:

  1) ingest_graph: JD 하나 -> 정규화 -> Writer 분석 -> 큐에 'drafted'로 저장
  2) executor_graph: 큐에서 'approved' 항목들을 읽어 -> Executor 실행

'배치 승인 게이트'는 그래프의 엣지가 아니라, queue_store의 status 필드
('drafted' -> 사람이 approve_batch() 호출 -> 'approved') 로 구현됩니다.
Executor 노드는 'approved'가 아닌 항목은 절대 건드리지 않으므로, 게이트로서의
역할은 동일하게 보장됩니다.
"""

from __future__ import annotations

import operator
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, StateGraph
from langgraph.types import Send

from . import queue_store
from .agents import writer as writer_agent
from .agents.platform_agent import PlatformAgent
from .jd_ingest import normalize_jd_input
from .state import GraphState


# ---- ingest_graph: 사용자가 JD 하나를 넣을 때마다 도는 그래프 ----

def _normalize_node(state: GraphState) -> GraphState:
    jd_text, image_block = normalize_jd_input(state["jd_input"])
    new_state = dict(state)
    if jd_text is not None:
        new_state["jd_text"] = jd_text
    if image_block is not None:
        new_state["_image_block"] = image_block  # graph 내부 전달용, GraphState 정식 필드는 아님
    return new_state  # type: ignore[return-value]


def _writer_node(state: GraphState) -> GraphState:
    profile_text = writer_agent._load_profile_text()
    result = writer_agent.run_writer_analysis(
        jd_text=state.get("jd_text"),
        image_block=state.get("_image_block"),
        profile_text=profile_text,
    )
    item_id = queue_store.add_item(
        platform=state["jd_input"].get("platform_hint") or result["platform_guess"],
        company=result["company"],
        job_title=result["job_title"],
        jd_text=state.get("jd_text") or "(이미지에서 추출)",
        fit_score=result["fit_score"],
        draft_resume_summary=result["resume_summary"],
        draft_cover_letter=result["cover_letter"],
        apply_url=state["jd_input"].get("url"),
    )
    new_state = dict(state)
    new_state["queue_item_id"] = item_id
    new_state["status"] = "drafted"
    new_state["fit_analysis"] = {
        "fit_score": result["fit_score"],
        "reasoning": result["reasoning"],
        "matched_strengths": result["matched_strengths"],
        "gaps": result["gaps"],
    }
    new_state["draft"] = {
        "resume_summary": result["resume_summary"],
        "cover_letter": result["cover_letter"],
        "highlighted_projects": result["highlighted_projects"],
    }
    return new_state  # type: ignore[return-value]


def build_ingest_graph():
    graph = StateGraph(GraphState)
    graph.add_node("normalize", _normalize_node)
    graph.add_node("writer", _writer_node)
    graph.set_entry_point("normalize")
    graph.add_edge("normalize", "writer")
    graph.add_edge("writer", END)
    return graph.compile()


def run_ingest(jd_input: dict) -> GraphState:
    app = build_ingest_graph()
    return app.invoke({"jd_input": jd_input})


# ---- executor_graph: approve-batch 이후에 실행하는 그래프 (플랫폼별 병렬 에이전트) ----
#
# 설계: 플랫폼 하나 = 에이전트 하나 = PlatformAgent 인스턴스 하나. approve-batch
# 이후 큐에 approved 상태로 남아있는 항목들을 훑어서, 항목이 있는 플랫폼마다
# LangGraph의 Send()로 "run_platform" 노드를 하나씩 병렬로 띄웁니다.
#
# 왜 이게 진짜 병렬인지: LangGraph는 같은 super-step에서 Send로 팬아웃된
# 노드들을 동시에 실행합니다 (내부적으로 스레드풀 사용, sync 노드 기준).
# 실제로 4개 플랫폼에 각각 1초짜리 sleep을 넣고 재봤을 때 총 소요시간이
# ~1초였습니다 (4초가 아니라) - 순차 실행이 아니라 진짜 동시 실행이라는 뜻입니다.
# 플랫폼마다 별도 브라우저 컨텍스트/로그인 세션을 쓰기 때문에 서로 간섭하지
# 않고, queue_store 쪽 파일 쓰기만 락으로 보호하면 안전합니다.
#
# 플랫폼 하나에서 예외가 나거나(예: saramin/jobkorea/linkedin은 아직 스텁이라
# NotImplementedError) 시간이 오래 걸려도, 다른 플랫폼 에이전트는 자기 몫을
# 끝까지 진행합니다 - 한 에이전트의 실패가 전체를 막지 않습니다.


class MultiPlatformState(TypedDict, total=False):
    platforms: Optional[list[str]]  # 명시적으로 주면 그 플랫폼들만, None이면 큐에서 자동 감지
    resume_file_path: Optional[str]
    dry_run: bool
    headless: bool
    results: Annotated[list[dict], operator.add]  # 병렬 브랜치들이 각자 추가 -> 자동 합쳐짐


def _run_platform_node(state: dict) -> dict:
    platform = state["platform"]
    agent = PlatformAgent(platform)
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
    platforms = state.get("platforms") or queue_store.distinct_platforms(status="approved")
    if not platforms:
        return END  # 승인된 항목이 있는 플랫폼이 하나도 없으면 아무 에이전트도 안 띄움
    return [Send("run_platform", {**state, "platform": p}) for p in platforms]


def build_executor_graph():
    graph = StateGraph(MultiPlatformState)
    graph.add_node("run_platform", _run_platform_node)
    graph.set_conditional_entry_point(_route_to_platforms)
    graph.add_edge("run_platform", END)
    return graph.compile()


def run_executor(
    platforms: Optional[list[str]] = None,
    resume_file_path: Optional[str] = None,
    dry_run: bool = True,
    headless: bool = True,
) -> list[dict]:
    """approved 항목이 있는 플랫폼마다 PlatformAgent를 병렬로 띄워 처리.

    platforms를 안 주면 큐에 approved로 남아있는 항목들의 플랫폼을 자동으로
    찾아서, 그 플랫폼들에 대해서만 에이전트를 띄웁니다 (할 일 없는 플랫폼은
    브라우저조차 안 띄움). 반환값은 플랫폼별 사이클 결과 리스트입니다.
    """
    app = build_executor_graph()
    out = app.invoke(
        {
            "platforms": platforms,
            "resume_file_path": resume_file_path,
            "dry_run": dry_run,
            "headless": headless,
            "results": [],
        }
    )
    return out.get("results", [])
