"""마스터 프로필을 채팅 턴 단위로 채우는 인터뷰.

setup_profile.py의 QUESTIONS/ORGANIZE_SYSTEM_PROMPT를 그대로 재사용한다 -
질문 목록과 "지어내지 말고 정리만" 원칙은 한 군데만 유지한다. 다른 점은 입력
방식뿐이다: setup_profile._ask()의 블로킹 input() 루프 대신, 대화 턴 하나에
질문 하나씩 주고받는다.

진행 상태(지금 몇 번째 질문인지, 지금까지 받은 답)는 인메모리 레지스트리에
둔다 - src/chat/login_sessions.py와 같은 패턴(단일 프로세스 전제, 프로세스가
재시작되면 진행 중이던 인터뷰는 날아간다 - 로컬 우선 단계의 알려진 한계)."""

from __future__ import annotations

import os
from typing import Optional

import anthropic

from ..db import profile_repo
from ..setup_profile import ORGANIZE_SYSTEM_PROMPT, QUESTIONS

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

_PROGRESS: dict[str, dict] = {}  # conversation_id -> {"index": int, "answers": dict}


async def advance(user_id: str, conversation_id: str, answer: Optional[str]) -> dict:
    """다음 질문을 반환하거나, 마지막 답변까지 다 받았으면 프로필을 정리해서 저장한다.

    반환값: {"done": False, "question": str} 또는
           {"done": True, "markdown_text": str}
    """
    state = _PROGRESS.setdefault(conversation_id, {"index": 0, "answers": {}})

    if answer is not None and state["index"] > 0:
        prev_key = QUESTIONS[state["index"] - 1][0]
        state["answers"][prev_key] = answer

    if state["index"] >= len(QUESTIONS):
        markdown = await _organize(state["answers"])
        profile_repo.save_profile(user_id, markdown)
        _PROGRESS.pop(conversation_id, None)
        return {"done": True, "markdown_text": markdown}

    _, question = QUESTIONS[state["index"]]
    state["index"] += 1
    return {"done": False, "question": question}


async def _organize(answers: dict) -> str:
    raw_answers_text = "\n\n".join(f"[{key}]\n{value}" for key, value in answers.items())
    client = anthropic.AsyncAnthropic()
    response = await client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=ORGANIZE_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"다음은 사용자 답변입니다:\n\n{raw_answers_text}"}],
    )
    return "".join(block.text for block in response.content if block.type == "text")
