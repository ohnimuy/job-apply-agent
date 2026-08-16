"""Writer Agent: JD를 읽고 마스터 프로필과 대조해서 적합도를 매기고,
JD에 맞춘 이력서 요약/자기소개서 초안을 씁니다.

여기서 지원 버튼을 누르는 일은 절대 하지 않습니다 (그건 Executor Agent 역할).
Writer Agent의 결과물은 항상 DB(src/db/queue_repo.py)에 'drafted' 상태로만
쌓이고, 사람이 배치 승인을 해야 다음 단계로 넘어갑니다.
"""

from __future__ import annotations

import os
from typing import Optional

import anthropic

from ..db import profile_repo

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

SYSTEM_PROMPT = """\
당신은 한 명의 실제 구직자를 대신해서 채용공고(JD)를 검토하고, \
그 사람의 '마스터 프로필'에 있는 사실만 근거로 이력서 요약과 자기소개서 초안을 쓰는 \
Writer Agent입니다.

지켜야 할 원칙:
1. 마스터 프로필에 없는 경력, 성과, 스킬을 지어내지 마세요. JD에 딱 맞는 경험이 \
   없다면 gaps에 정직하게 적고, 있는 것 중 가장 관련 있는 것만 강조하세요.
2. fit_score는 과장하지 말고 냉정하게 매기세요. 낮은 점수도 유용한 정보입니다 \
   (사용자가 지원 여부를 판단하는 데 씁니다).
3. cover_letter는 실제로 이 회사와 이 포지션에 대한 구체적인 이유를 담아야 하고, \
   여러 회사에 복붙 가능한 뻔한 문구는 피하세요.
4. 이 결과물은 사람이 반드시 한 번 검토합니다. 확신이 안 서는 부분은 자연스럽게 \
   솔직하게 쓰고, 사람이 고치기 쉽게 만드세요.
"""

ANALYSIS_TOOL = {
    "name": "submit_jd_analysis",
    "description": "JD 분석 결과와 초안을 구조화된 형태로 제출합니다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "company": {"type": "string", "description": "회사명 (알 수 없으면 빈 문자열)"},
            "job_title": {"type": "string", "description": "포지션명"},
            "platform_guess": {
                "type": "string",
                "description": "이 JD가 올라온 플랫폼 추정 (예: wanted, saramin, jobkorea, linkedin, unknown)",
            },
            "fit_score": {
                "type": "integer",
                "description": "0~100 사이 적합도 점수. 마스터 프로필 기준으로 냉정하게 평가.",
            },
            "reasoning": {"type": "string", "description": "fit_score를 왜 그렇게 매겼는지 짧은 설명"},
            "matched_strengths": {
                "type": "array",
                "items": {"type": "string"},
                "description": "JD 요구사항과 실제로 맞아떨어지는 마스터 프로필 상의 강점들",
            },
            "gaps": {
                "type": "array",
                "items": {"type": "string"},
                "description": "JD가 원하지만 마스터 프로필에 근거가 부족한 부분들 (정직하게)",
            },
            "resume_summary": {
                "type": "string",
                "description": "이 JD에 맞춰 재구성한 경력 요약 (마스터 프로필 사실 기반)",
            },
            "cover_letter": {"type": "string", "description": "이 JD/회사에 맞춘 자기소개서 초안"},
            "highlighted_projects": {
                "type": "array",
                "items": {"type": "string"},
                "description": "이 지원에서 특히 강조하면 좋은 프로젝트/경력 이름들",
            },
        },
        "required": [
            "company",
            "job_title",
            "platform_guess",
            "fit_score",
            "reasoning",
            "matched_strengths",
            "gaps",
            "resume_summary",
            "cover_letter",
            "highlighted_projects",
        ],
    },
}


def _load_profile_text(user_id: str) -> str:
    """사용자별 마스터 프로필을 DB에서 읽는다 (src/db/profile_repo.py).

    이전에는 전역 PROFILE_PATH 파일 하나였지만, 서비스 재설계로 유저별 Profile
    행으로 옮겼다 - 없거나 너무 짧을 때의 가드는 profile_repo가 그대로 갖고 있다."""
    return profile_repo.get_profile_text(user_id)


def run_writer_analysis(
    jd_text: Optional[str], image_block: Optional[dict], profile_text: str
) -> dict:
    """Claude 호출 부분만 떼어낸 저수준 함수. src/graphs/ingest_graph.py의
    writer 노드가 이 함수를 순수 함수 그대로 재사용합니다 (I/O는 호출자 책임)."""
    content: list[dict] = []
    if image_block is not None:
        content.append(image_block)
        content.append(
            {
                "type": "text",
                "text": (
                    "위 이미지는 채용공고 캡처입니다. 이미지에서 JD 내용을 읽어서 분석해주세요.\n\n"
                    f"[마스터 프로필]\n{profile_text}"
                ),
            }
        )
    else:
        content.append(
            {
                "type": "text",
                "text": (
                    f"[채용공고 원문]\n{jd_text}\n\n"
                    f"[마스터 프로필]\n{profile_text}"
                ),
            }
        )

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=[ANALYSIS_TOOL],
        tool_choice={"type": "tool", "name": "submit_jd_analysis"},
        messages=[{"role": "user", "content": content}],
    )

    tool_use_block = next(b for b in response.content if b.type == "tool_use")
    return tool_use_block.input
