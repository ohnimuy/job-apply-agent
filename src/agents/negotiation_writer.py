"""연봉협상/승진 자료 생성 Agent.

writer.py(JD 매칭)와는 다른 결과물 타입이다 - 특정 채용공고가 아니라, 지금
다니는 회사에 제출할 "이 정도 임팩트를 냈다"는 근거 문서를 원장에서 뽑는다.
이직 여부와 무관하게 쓸 수 있다는 게 이 프로젝트의 새 방향("커리어 관리
에이전트")의 핵심 축 중 하나.

writer.py는 sync anthropic.Anthropic()을 쓰는데, LangGraph 노드가 스레드풀에서
돌려주기 때문이다. 이 모듈은 채팅 dispatch(비동기 경로)에서 바로 호출되므로,
src/chat/profile_interview.py가 이미 쓰는 AsyncAnthropic() 패턴을 따른다.

get_profile_text(user_id)는 원장이 비어있으면 FileNotFoundError를 던지는데,
그건 run_turn()의 dispatch 안에서 잡아주는 전역 try/except가 없어서 턴 전체를
깨뜨린다 - 그래서 여기서는 get_ledger()/is_ledger_effectively_empty()를 직접
호출해서 비어있으면 정상적으로 {"error": ...}를 반환한다."""

from __future__ import annotations

import os
from typing import Optional

import anthropic

from ..db import profile_repo
from ..profile_schema import find_ledger_gaps, is_ledger_effectively_empty, render_ledger_as_text

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

SYSTEM_PROMPT = """\
당신은 한 명의 실제 직장인을 대신해서, 그 사람의 '마스터 프로필'에 있는 \
사실만 근거로 연봉협상/승진 논의에 쓸 근거 자료를 작성하는 Agent입니다.

지켜야 할 원칙:
1. 마스터 프로필에 없는 성과나 숫자를 지어내지 마세요. 정량화된 근거가 없는 \
   부분은 정직하게 "정성적으로만 서술 가능"이라고 밝히고, 있는 것 중 가장 \
   설득력 있는 것만 강조하세요.
2. impact_highlights의 evidence_source에는 반드시 그 성과가 어느 회사/기간/ \
   프로젝트에서 나온 것인지 원장 표현을 그대로 인용해서 적으세요 - 사용자가 \
   직접 사실 확인을 할 수 있어야 합니다.
3. quantified는 실제로 숫자(%, 건수, 금액, 인원 등)가 원장에 있을 때만 true로 \
   표시하세요. 숫자 없이 정성적으로만 쓴 성과는 false로 표시하세요.
4. document_markdown은 실제로 사람 앞에서 말하거나 문서로 제출할 수 있는 \
   자연스러운 톤으로 쓰세요. 여러 회사에 복붙 가능한 뻔한 문구는 피하세요.
5. 이 결과물은 사람이 반드시 한 번 검토합니다. 과장하지 말고, 확신이 안 서는 \
   부분은 사람이 고치기 쉽게 솔직하게 쓰세요.
"""

NEGOTIATION_TOOL_NAME = "submit_negotiation_brief"

NEGOTIATION_TOOL = {
    "name": NEGOTIATION_TOOL_NAME,
    "description": "연봉협상/승진 근거 자료를 구조화된 형태로 제출합니다.",
    "input_schema": {
        "type": "object",
        "properties": {
            "period_covered": {
                "type": "string",
                "description": "이 자료가 다루는 기간 (예: '2024.03 ~ 현재', '최근 1년')",
            },
            "impact_highlights": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "highlight": {"type": "string", "description": "성과 한 줄 요약"},
                        "evidence_source": {
                            "type": "string",
                            "description": "원장에서 이 성과가 나온 회사/기간/프로젝트 (원장 표현 인용)",
                        },
                        "quantified": {
                            "type": "boolean",
                            "description": "원장에 실제 숫자(%, 건수, 금액 등) 근거가 있으면 true",
                        },
                    },
                    "required": ["highlight", "evidence_source", "quantified"],
                },
                "description": "협상에서 제시할 핵심 성과 목록",
            },
            "growth_narrative": {
                "type": "string",
                "description": "이 기간 동안 역할/책임 범위가 어떻게 커졌는지에 대한 서술",
            },
            "document_markdown": {
                "type": "string",
                "description": "실제로 제출/발화 가능한 형태의 전체 문서 (마크다운)",
            },
        },
        "required": ["period_covered", "impact_highlights", "growth_narrative", "document_markdown"],
    },
}


async def generate_negotiation_brief(user_id: str, focus: Optional[str] = None) -> dict:
    """연봉협상/승진 자료를 생성한다.

    반환값: {"error": str} 또는
           {period_covered, impact_highlights, growth_narrative,
            document_markdown, remaining_gaps}
    remaining_gaps는 find_ledger_gaps() 재사용 - 이 자료를 더 설득력 있게
    만들려면 원장에서 뭘 더 보완해야 하는지를 자연스럽게 같이 알려준다."""
    ledger = profile_repo.get_ledger(user_id)
    if is_ledger_effectively_empty(ledger):
        return {"error": "마스터 프로필이 비어있어서 연봉협상 자료를 만들 수 없습니다. 먼저 프로필을 채워주세요."}

    profile_text = render_ledger_as_text(ledger)
    focus_line = f"\n\n[특별히 강조하고 싶은 부분]\n{focus}" if focus else ""

    client = anthropic.AsyncAnthropic()
    response = await client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=SYSTEM_PROMPT,
        tools=[NEGOTIATION_TOOL],
        tool_choice={"type": "tool", "name": NEGOTIATION_TOOL_NAME},
        messages=[
            {
                "role": "user",
                "content": f"[마스터 프로필]\n{profile_text}{focus_line}",
            }
        ],
    )

    tool_use_block = next(b for b in response.content if b.type == "tool_use")
    result = dict(tool_use_block.input)
    result["remaining_gaps"] = find_ledger_gaps(ledger)
    return result
