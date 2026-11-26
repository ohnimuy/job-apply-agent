"""이력 원장(career ledger)을 채팅 턴 단위로 채우는 인터뷰 + 수시 업데이트.

setup_profile.py의 QUESTIONS/BOOTSTRAP_SYSTEM_PROMPT를 그대로 재사용한다 -
질문 목록과 "지어내지 말고 구조화만" 원칙은 한 군데만 유지한다. 다른 점은
입력 방식뿐이다: setup_profile._ask()의 블로킹 input() 루프 대신, 대화 턴
하나에 질문 하나씩 주고받는다.

진행 상태(지금 몇 번째 질문인지, 지금까지 받은 답)는 인메모리 레지스트리에
둔다 - src/chat/login_sessions.py와 같은 패턴(단일 프로세스 전제, 프로세스가
재시작되면 진행 중이던 인터뷰는 날아간다 - 로컬 우선 단계의 알려진 한계).

2026-08-17 이력 원장 재설계로 이 모듈에 두 가지 진입점이 생겼다:
- advance(): 최초 부트스트랩 인터뷰 (QUESTIONS 7개를 순서대로).
- merge_freeform(): 인터뷰가 끝난 뒤 아무 때나 - 대화 중 자연스럽게 언급된
  새 정보나, JD 분석의 gaps에 대한 답을 기존 원장에 반영한다. 둘 다 같은
  submit_career_ledger tool-use 스키마(src/profile_schema.py)를 공유하고,
  "실제로 말한 것만 반영" 원칙도 공유한다."""

from __future__ import annotations

import os
from typing import Optional

import anthropic

from ..db import profile_repo
from ..profile_schema import (
    LEDGER_TOOL,
    LEDGER_TOOL_NAME,
    CareerLedger,
    find_ledger_gaps,
    render_ledger_as_text,
)
from ..setup_profile import BOOTSTRAP_SYSTEM_PROMPT, QUESTIONS

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

MERGE_SYSTEM_PROMPT = """\
당신은 사용자의 기존 커리어 원장(career ledger)에 새로 알려준 정보를 반영해
갱신하는 역할입니다. 반드시 submit_career_ledger 툴로 전체 원장을 다시
제출하세요.

지켜야 할 원칙:
1. [기존 원장]의 내용 중 이번 [새 정보]와 무관한 부분은 그대로 유지하세요 -
   빼먹거나 지우지 마세요.
2. [새 정보]에 없는 사실을 추가하거나 지어내지 마세요.
3. [새 정보]가 기존 항목(회사/프로젝트 등)을 갱신하는 내용이면 해당 항목을
   찾아 고치고, 새 항목이면 추가하세요.
4. 전체 원장(모든 필드)을 항상 다시 제출하세요 - 일부만 보내면 나머지가
   사라진 것으로 간주됩니다.
5. [새 정보]에 이직/퇴사/입사 소식이 있으면 work_experiences의 is_current를
   갱신하세요 - 새 회사에 입사했다는 내용이면 그 항목을 is_current=true로
   추가/수정하고, 기존에 is_current=true였던 다른 항목은 false로 바꾸세요
   (한 번에 한 회사만 재직 중).
"""

_PROGRESS: dict[str, dict] = {}  # conversation_id -> {"index": int, "answers": dict}


async def _call_ledger_tool(system_prompt: str, user_content: str) -> CareerLedger:
    client = anthropic.AsyncAnthropic()
    response = await client.messages.create(
        model=MODEL,
        max_tokens=8192,
        system=system_prompt,
        tools=[LEDGER_TOOL],
        tool_choice={"type": "tool", "name": LEDGER_TOOL_NAME},
        messages=[{"role": "user", "content": user_content}],
    )
    tool_use_block = next(b for b in response.content if b.type == "tool_use")
    return CareerLedger.model_validate(tool_use_block.input)


async def advance(user_id: str, conversation_id: str, answer: Optional[str]) -> dict:
    """다음 질문을 반환하거나, 마지막 답변까지 다 받았으면 원장을 구조화해서 저장한다.

    반환값: {"done": False, "question": str} 또는
           {"done": True, "rendered_text": str}
    """
    state = _PROGRESS.setdefault(conversation_id, {"index": 0, "answers": {}})

    if answer is not None and state["index"] > 0:
        prev_key = QUESTIONS[state["index"] - 1][0]
        state["answers"][prev_key] = answer

    if state["index"] >= len(QUESTIONS):
        existing = profile_repo.get_ledger(user_id)
        ledger = await _organize(state["answers"], existing)
        profile_repo.save_ledger(user_id, ledger)
        _PROGRESS.pop(conversation_id, None)
        return {"done": True, "rendered_text": render_ledger_as_text(ledger)}

    _, question = QUESTIONS[state["index"]]
    state["index"] += 1
    return {"done": False, "question": question}


async def _organize(answers: dict, existing: Optional[CareerLedger] = None) -> CareerLedger:
    """인터뷰 답변을 구조화된 원장으로 만든다.

    existing이 주어지고 비어있지 않으면(예: 회원가입 폼에서 이름을 먼저
    받아 미리 채워둔 경우) 그 내용을 프롬프트에 같이 넣어서, 인터뷰
    결과로 완전히 덮어써지지 않고 유지/병합되게 한다 - merge_freeform()과
    같은 "기존 원장 + 새 정보" 패턴."""
    raw_answers_text = "\n\n".join(f"[{key}]\n{value}" for key, value in answers.items())
    # is_ledger_effectively_empty()는 "JD 매칭에 쓸 수 있는가"(pitch/경력/
    # 프로젝트 유무) 기준이라 여기엔 안 맞는다 - 가입 시 이름만 미리 채워둔
    # 원장은 그 기준으론 "비어있음"으로 잡히지만, 그래도 버리면 안 되는
    # 값이다. 진짜 완전히 빈 기본값(CareerLedger())과만 비교한다.
    if existing is not None and existing != CareerLedger():
        content = (
            f"[이미 알고 있는 정보 (JSON)]\n{existing.model_dump_json(indent=2)}\n\n"
            f"다음은 사용자 인터뷰 답변입니다:\n\n{raw_answers_text}"
        )
    else:
        content = f"다음은 사용자 답변입니다:\n\n{raw_answers_text}"
    return await _call_ledger_tool(BOOTSTRAP_SYSTEM_PROMPT, content)


async def merge_freeform(user_id: str, text: str) -> dict:
    """대화 중 언급된 새 정보(또는 gaps에 대한 답변)를 기존 원장에 반영한다.

    반환값: {"saved": True, "rendered_text": str, "remaining_gaps": list[str]}
    """
    existing = profile_repo.get_ledger(user_id)
    user_content = f"[기존 원장 (JSON)]\n{existing.model_dump_json(indent=2)}\n\n[새 정보]\n{text}"
    ledger = await _call_ledger_tool(MERGE_SYSTEM_PROMPT, user_content)
    profile_repo.save_ledger(user_id, ledger)
    return {
        "saved": True,
        "rendered_text": render_ledger_as_text(ledger),
        "remaining_gaps": find_ledger_gaps(ledger),
    }
