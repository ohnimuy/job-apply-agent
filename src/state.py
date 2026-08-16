"""LangGraph 그래프 상태 정의.

이 상태는 JD 하나가 들어와서 초안이 만들어지고, 배치 승인을 거쳐
제출되기까지의 전체 흐름을 표현합니다. 그래프 노드들은 이 상태를
읽고 일부 필드를 채워 다음 노드로 넘깁니다.
"""

from __future__ import annotations

from typing import Literal, Optional, TypedDict


class JDInput(TypedDict, total=False):
    """사용자가 넣어준 채용공고 원본. 세 가지 형태 중 하나를 채우면 됩니다."""

    url: Optional[str]
    raw_text: Optional[str]
    image_path: Optional[str]
    platform_hint: Optional[str]  # "wanted" 등, 없으면 자동 추정 시도


class FitAnalysis(TypedDict):
    fit_score: int  # 0~100, Writer Agent의 주관적 적합도 판단
    reasoning: str
    matched_strengths: list[str]
    gaps: list[str]  # 마스터 프로필에 없어서 채우기 애매한 요구사항


class Draft(TypedDict):
    resume_summary: str  # 이 JD에 맞춰 재구성한 경력 요약
    cover_letter: str
    highlighted_projects: list[str]


ApplicationStatus = Literal[
    "drafted",  # Writer Agent가 초안까지 만든 상태, 배치 승인 대기
    "approved",  # 사용자가 배치 승인함, Executor 처리 대기
    "submitted",  # Executor가 실제로 제출 완료
    "failed",  # Executor 시도했으나 실패 (재시도 또는 수동 처리 필요)
    "skipped",  # 사용자가 이 건은 제외하기로 함
]


class GraphState(TypedDict, total=False):
    jd_input: JDInput
    user_id: str  # 어느 유저의 요청인지 (src/db/* 조회/기록에 필요)
    platform: str
    jd_text: str  # 정규화된 JD 본문 (URL/이미지에서 추출된 결과 포함)
    company: str
    job_title: str
    fit_analysis: FitAnalysis
    draft: Draft
    queue_item_id: str
    status: ApplicationStatus
    decision: str  # approval_gate의 interrupt() 재개값 ("approved" | "skipped")
    error: Optional[str]
