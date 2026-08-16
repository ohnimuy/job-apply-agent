"""Writer Agent: JD를 읽고 마스터 프로필과 대조해서 적합도를 매기고,
JD에 맞춘 이력서 요약/자기소개서 초안을 씁니다.

여기서 지원 버튼을 누르는 일은 절대 하지 않습니다 (그건 Executor Agent 역할).
Writer Agent의 결과물은 항상 queue_store에 'drafted' 상태로만 쌓이고,
사람이 배치 승인을 해야 다음 단계로 넘어갑니다.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Optional

import anthropic

from .. import queue_store
from ..jd_ingest import normalize_jd_input
from ..state import JDInput

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")
PROFILE_PATH = Path(os.environ.get("PROFILE_PATH", "./profile/master_profile.md"))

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


def _load_profile_text() -> str:
    if not PROFILE_PATH.exists():
        raise FileNotFoundError(
            f"마스터 프로필이 없습니다: {PROFILE_PATH}. "
            "먼저 `python cli.py setup-profile` 을 실행해서 채워주세요."
        )
    text = PROFILE_PATH.read_text(encoding="utf-8")
    if len(text.strip()) < 200:
        raise ValueError(
            "마스터 프로필이 너무 비어 있어요. 이 상태로 매칭하면 품질이 나빠집니다. "
            "`python cli.py setup-profile` 로 먼저 채워주세요."
        )
    return text


def run_writer_analysis(
    jd_text: Optional[str], image_block: Optional[dict], profile_text: str
) -> dict:
    """Claude 호출 부분만 떼어낸 저수준 함수. graph.py의 writer_node에서도 재사용합니다."""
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


def analyze_and_draft(jd_input: JDInput, apply_url: Optional[str] = None) -> dict:
    """JD 하나를 분석해서 초안을 만들고, 대기열에 'drafted' 상태로 추가합니다.

    반환값에는 방금 만든 queue item의 id가 포함됩니다.
    """
    profile_text = _load_profile_text()
    jd_text, image_block = normalize_jd_input(jd_input)

    result = run_writer_analysis(jd_text, image_block, profile_text)

    item_id = queue_store.add_item(
        platform=jd_input.get("platform_hint") or result["platform_guess"],
        company=result["company"],
        job_title=result["job_title"],
        jd_text=jd_text or "(이미지에서 추출)",
        fit_score=result["fit_score"],
        draft_resume_summary=result["resume_summary"],
        draft_cover_letter=result["cover_letter"],
        apply_url=apply_url or jd_input.get("url"),
    )

    result["queue_item_id"] = item_id
    return result


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("사용법: python -m src.agents.writer '<JD 텍스트 또는 URL>'")
        sys.exit(1)

    arg = sys.argv[1]
    jd_input: JDInput = {"url": arg} if arg.startswith("http") else {"raw_text": arg}
    out = analyze_and_draft(jd_input)
    print(json.dumps(out, ensure_ascii=False, indent=2))
