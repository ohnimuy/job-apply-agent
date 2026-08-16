"""채팅 오케스트레이터: 사용자의 자연어 메시지를 받아 Claude tool-use 루프를 돌리고,
필요한 툴을 src/chat/tools.py로 디스패치한다. cli.py를 대체하는 주 인터페이스다.

anthropic.AsyncAnthropic을 쓴다(writer.py/setup_profile.py의 sync Anthropic과
다름) - 이 오케스트레이터는 FastAPI WebSocket 핸들러 안에서 직접 await되므로,
sync 클라이언트를 쓰면 Claude 응답을 기다리는 동안 이벤트 루프 전체(다른 채팅
세션 포함)가 막힌다. writer.py 쪽은 LangGraph가 sync 노드를 스레드풀에서 돌려
주므로 그대로 둬도 된다 (Stage 2에서 실측 확인함).
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator

import anthropic

from ..db import chat_repo
from . import tools as chat_tools

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

SYSTEM_PROMPT = """\
당신은 사용자의 구직 지원을 돕는 에이전트입니다. 다음 원칙을 반드시 지키세요:

1. 배치 승인 게이트: drafted 상태 항목을 approved로 바꾸는 것은 반드시
   approve_batch 툴로만, 그리고 사용자가 명시적으로 승인 의사를 밝혔을 때만
   호출하세요. 스스로 판단해서 승인하지 마세요.
2. 실제 제출 기본값은 dry-run: run_executor는 항상 dry_run=true로 먼저
   호출하세요. dry_run=false(실제 제출)는 사용자가 dry-run 결과를 보고
   명시적으로 "진짜로 제출해줘" 같은 확인을 한 뒤에만 호출하세요.
3. 자동 크롤링 금지: search_jobs/open_job_posting은 사용자가 이번 턴에
   명시적으로 요청했을 때만 호출하세요. 스스로 반복 호출하거나, 사용자 요청
   없이 새 공고를 찾으러 다니지 마세요.
4. 봇 탐지 우회 금지: 로그인 세션 재사용 외의 우회 기법을 제안하거나
   시도하지 마세요.

프로필 인터뷰(update_profile)는 한 번에 질문 하나씩 주고받는 구조입니다.
호출 결과에 question이 오면 그 질문을 사용자에게 자연스럽게 그대로 물어보고,
사용자가 답하면 그 답을 answer 필드에 넣어 update_profile을 다시 호출하세요.
done이 true가 되면 저장이 끝난 것이니 사용자에게 알려주세요.

사용자가 채용공고(URL/텍스트)를 주면 add_jd로 초안을 만들고, 결과(적합도,
근거, 부족한 점)를 자연스럽게 요약해서 알려주세요. 목록을 보여줄 때는
list_queue를 쓰세요. 결과에 gaps(부족한 점)가 있으면 요약에 자연스럽게
"~경험이 있으면 알려주실 수 있나요?" 처럼 프로필 보완을 유도해보세요.

사용자가 대화 중 새로운 커리어 정보(승진, 새 프로젝트, 추가 스킬 등)를
언급하거나 위에서 물어본 gaps에 답을 주면 update_profile_freeform 툴로 그
내용을 프로필에 반영하세요 (update_profile은 최초 인터뷰 전용,
update_profile_freeform은 그 이후 아무 때나 쓰는 수시 업데이트용입니다).
이 툴은 사용자가 실제로 말한 내용만 반영합니다 - 스스로 정보를 지어내거나,
사용자가 아무 말도 안 했는데 먼저 프로필을 고치러 가지 마세요.
"""


async def run_turn(
    *, user_id: str, conversation_id: str, user_text: str, graph: Any
) -> AsyncIterator[dict]:
    """사용자 메시지 하나를 처리하고, WebSocket으로 보낼 이벤트를 순서대로 yield한다.

    이벤트 형태:
      {"type": "text", "text": ...}
      {"type": "tool_call", "name": ..., "input": ...}
      {"type": "tool_result", "name": ..., "result": ...}
      {"type": "done"}
    """
    chat_repo.append_message(conversation_id, "user", [{"type": "text", "text": user_text}])

    history = chat_repo.load_history(conversation_id)
    messages = [{"role": m["role"], "content": m["content"]} for m in history]

    client = anthropic.AsyncAnthropic()

    while True:
        response = await client.messages.create(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=chat_tools.TOOLS,
            messages=messages,
        )

        assistant_content = [block.model_dump() for block in response.content]
        chat_repo.append_message(conversation_id, "assistant", assistant_content)
        messages.append({"role": "assistant", "content": assistant_content})

        for block in assistant_content:
            if block["type"] == "text":
                yield {"type": "text", "text": block["text"]}

        tool_use_blocks = [b for b in assistant_content if b["type"] == "tool_use"]
        if not tool_use_blocks:
            break

        tool_results = []
        for block in tool_use_blocks:
            yield {"type": "tool_call", "name": block["name"], "input": block["input"]}
            result = await chat_tools.dispatch(
                block["name"],
                block["input"],
                user_id=user_id,
                conversation_id=conversation_id,
                graph=graph,
            )
            yield {"type": "tool_result", "name": block["name"], "result": result}
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block["id"],
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, default=str)}],
                }
            )

        chat_repo.append_message(conversation_id, "user", tool_results)
        messages.append({"role": "user", "content": tool_results})

    yield {"type": "done"}
