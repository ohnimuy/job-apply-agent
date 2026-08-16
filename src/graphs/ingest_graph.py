"""JD 하나가 들어올 때마다 도는 그래프.

normalize -> writer -> approval_gate -> (mark_approved | mark_skipped) -> END

src/graph.py(이전 설계)의 상단 docstring은 "Writer -> interrupt(배치 승인 대기)
-> Executor"를 하나의 그래프로 표현하려다가, "이 도구는 하루 종일 켜져 있는
서버가 아니라 CLI라서" 보류했었다. 이제 실제로 상시 구동되는 서비스가 됐으므로
그 판단을 뒤집는다 - 배치 승인 게이트를 LangGraph의 interrupt() +
AsyncSqliteSaver(src/checkpointer.py)로 구현한다.

핵심 제약(승인 게이트에서 가장 깨지기 쉬운 지점): approval_gate 노드는
interrupt() 호출과 그 결과를 반환하는 것 외에 절대 다른 로직을 넣으면 안 된다.
LangGraph는 그래프가 재개될 때 멈춰 있던 노드를 처음부터 다시 실행하기 때문에,
writer와 interrupt()가 한 노드에 있으면 재개할 때마다 Claude 호출과 DB 삽입이
중복된다. 그래서 writer(비싼 작업)와 approval_gate(순수 interrupt)를 반드시
별도 노드/엣지로 분리했다 - 실측으로 재개 시 writer가 다시 호출되지 않음을
확인했다.

executor_graph(승인된 항목을 실제로 제출하는, 플랫폼별 Send() 팬아웃 그래프)는
checkpointer가 필요 없다 - 멈추지 않는 별도 그래프로 유지한다
(src/graphs/executor_graph.py). "배치 승인"과 "실제 제출"은 이 설계에서도
여전히 분리된 두 액션이다 (오늘의 approve-batch/run-executor 2단계 흐름과 동일).
"""

from __future__ import annotations

import uuid
from typing import Literal

from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from ..agents import writer as writer_agent
from ..db import queue_repo
from ..jd_ingest import normalize_jd_input
from ..state import GraphState


def _normalize_node(state: GraphState) -> GraphState:
    jd_text, image_block = normalize_jd_input(state["jd_input"])
    new_state = dict(state)
    if jd_text is not None:
        new_state["jd_text"] = jd_text
    if image_block is not None:
        new_state["_image_block"] = image_block  # graph 내부 전달용, GraphState 정식 필드는 아님
    return new_state  # type: ignore[return-value]


def _writer_node(state: GraphState) -> GraphState:
    profile_text = writer_agent._load_profile_text(state["user_id"])
    result = writer_agent.run_writer_analysis(
        jd_text=state.get("jd_text"),
        image_block=state.get("_image_block"),
        profile_text=profile_text,
    )
    queue_repo.add_item(
        id=state["queue_item_id"],
        user_id=state["user_id"],
        platform=state["jd_input"].get("platform_hint") or result["platform_guess"],
        company=result["company"],
        job_title=result["job_title"],
        jd_text=state.get("jd_text") or "(이미지에서 추출)",
        apply_url=state["jd_input"].get("url"),
        fit_score=result["fit_score"],
        reasoning=result["reasoning"],
        matched_strengths=result["matched_strengths"],
        gaps=result["gaps"],
        draft_resume_summary=result["resume_summary"],
        draft_cover_letter=result["cover_letter"],
        highlighted_projects=result["highlighted_projects"],
    )
    new_state = dict(state)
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


def _approval_gate_node(state: GraphState) -> dict:
    # 이 함수는 반드시 interrupt() 호출 + 결과 반환 외에 아무것도 하면 안 된다
    # (모듈 docstring "핵심 제약" 참고).
    decision = interrupt(
        {
            "queue_item_id": state["queue_item_id"],
            "fit_analysis": state.get("fit_analysis"),
        }
    )
    return {"decision": decision}


def _route_after_gate(state: GraphState) -> Literal["approved", "skipped"]:
    return "approved" if state.get("decision") == "approved" else "skipped"


def _mark_approved_node(state: GraphState) -> dict:
    queue_repo.mark_approved(state["queue_item_id"])
    return {"status": "approved"}


def _mark_skipped_node(state: GraphState) -> dict:
    queue_repo.skip_items(state["user_id"], [state["queue_item_id"]])
    return {"status": "skipped"}


def build_ingest_graph(checkpointer):
    graph = StateGraph(GraphState)
    graph.add_node("normalize", _normalize_node)
    graph.add_node("writer", _writer_node)
    graph.add_node("approval_gate", _approval_gate_node)
    graph.add_node("mark_approved", _mark_approved_node)
    graph.add_node("mark_skipped", _mark_skipped_node)
    graph.set_entry_point("normalize")
    graph.add_edge("normalize", "writer")
    graph.add_edge("writer", "approval_gate")
    graph.add_conditional_edges(
        "approval_gate",
        _route_after_gate,
        {"approved": "mark_approved", "skipped": "mark_skipped"},
    )
    graph.add_edge("mark_approved", END)
    graph.add_edge("mark_skipped", END)
    return graph.compile(checkpointer=checkpointer)


async def start_ingest(graph, user_id: str, jd_input: dict) -> str:
    """JD 하나를 받아 normalize -> writer -> interrupt까지 실행하고 멈춘다.

    반환값은 새로 만든 queue item id인 동시에 이 그래프 실행의 thread_id다
    (QueueItem.id == thread_id로만 DB와 checkpointer를 연결한다 - 계획 문서
    "핵심 설계 결정" 참고. checkpointer는 절대 목록 조회용으로 쓰지 않는다).
    """
    item_id = uuid.uuid4().hex[:8]
    config = {"configurable": {"thread_id": item_id}}
    await graph.ainvoke(
        {"jd_input": jd_input, "user_id": user_id, "queue_item_id": item_id},
        config=config,
    )
    return item_id


async def resume_ingest(graph, item_id: str, decision: Literal["approved", "skipped"]) -> None:
    """"approved" 또는 "skipped"로 재개한다. 배치 승인은 여러 item_id에 대해
    이 함수를 동시에(asyncio.gather) 호출하는 것으로 구현한다 (Stage 3/4)."""
    config = {"configurable": {"thread_id": item_id}}
    await graph.ainvoke(Command(resume=decision), config=config)
