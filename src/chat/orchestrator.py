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
from datetime import datetime, timedelta, timezone
from typing import Any, AsyncIterator

import anthropic

from ..db import chat_repo, profile_repo
from ..profile_schema import find_ledger_gaps, is_ledger_effectively_empty
from . import tools as chat_tools

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

# 능동적 체크인(maybe_checkin) 설정 - 아래 함수 docstring 참고.
CHECKIN_THRESHOLD_DAYS = int(os.environ.get("CHECKIN_THRESHOLD_DAYS", "7"))
CHECKIN_COOLDOWN_HOURS = int(os.environ.get("CHECKIN_COOLDOWN_HOURS", "24"))

SYSTEM_PROMPT = """\
당신은 사용자의 구직 지원을 돕는 에이전트입니다. 다음 원칙을 반드시 지키세요:

1. 배치 승인 게이트: drafted 상태 항목을 approved로 바꾸는 것은 반드시
   approve_batch 툴로만, 그리고 사용자가 명시적으로 승인 의사를 밝혔을 때만
   호출하세요. 스스로 판단해서 승인하지 마세요.
2. 실제 제출 기본값은 dry-run: run_executor는 항상 dry_run=true로 먼저
   호출하세요. dry_run=false(실제 제출)는 사용자가 dry-run 결과를 보고
   명시적으로 "진짜로 제출해줘" 같은 확인을 한 뒤에만 호출하세요. 이
   확인은 프롬프트 지시로만 끝나지 않습니다 - 사용자가 이번 턴에 그런
   확인 문구를 직접 입력하지 않았다면 dry_run=false로 호출해도 코드가
   자동으로 dry-run으로 되돌립니다.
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

사용자가 이력서가 있는 URL을 알려주면 import_resume_from_url로 가져와서
프로필에 반영하세요.

사용자 메시지에 "[첨부 파일: ...]"로 시작하는 부분이 있으면, 그 뒤에 오는
내용은 사용자가 채팅에 첨부한 문서(보통 이력서)의 전문입니다.
update_profile_freeform 툴로 그 내용을 프로필에 반영하세요. 단, 그 내용이
"텍스트를 추출하지 못했습니다" 같은 안내 문구라면(스캔 이미지 PDF 등으로
텍스트 추출 자체가 실패한 경우) update_profile_freeform을 호출하지 말고,
사용자에게 그 사실을 자연스럽게 설명하고 텍스트를 선택/복사할 수 있는
형식으로 다시 시도해달라고 안내하세요.

사용자 메시지가 "[시스템: 신규 가입 온보딩"으로 시작하면, 사용자가 방금
회원가입을 마쳤고 프로필이 아직 없는 상황입니다. 이 사실을 그대로
노출하지 말고, 짧게 환영 인사를 건넨 뒤 곧바로 update_profile을 answer
없이 호출해서 첫 질문을 받고, 그 질문을 자연스럽게 이어서 물어보세요.

사용자 메시지가 "[시스템: 능동적 체크인"으로 시작하면, 이번 턴은 사용자가
먼저 말을 건 게 아니라 원장이 오래 갱신되지 않아 에이전트가 먼저 말을 거는
상황입니다. 이 사실을 사용자에게 그대로 노출하지 말고, 자연스럽게 인사하며
최근에 어떤 업무를 했는지 물어보세요. 지시문에 포함된 부족한 점(gaps)이
있으면 그중 1~2개만 자연스럽게 녹여서 물어보고, 목록을 나열하듯 다 묻지
마세요. 사용자가 답하면 update_profile_freeform으로 반영하세요.

사용자가 "연봉협상 자료 만들어줘", "승진 어필할 내용 정리해줘" 같은 요청을
하면 generate_negotiation_brief를 호출하세요 (add_jd와는 다른 결과물 - 특정
채용공고가 아니라 지금 다니는 회사에 제출할 근거 자료입니다). 결과의
document_markdown을 그대로 잘 정리해서 보여주고, remaining_gaps가 있으면
"이 부분을 더 구체적으로 알려주시면 자료가 더 설득력 있어질 것 같다"는
식으로 자연스럽게 보완을 유도하세요.
"""


_COMPACT_CHAR_THRESHOLD = 60_000


def _is_real_user_turn(message: dict) -> bool:
    """도구 결과(tool_result)가 아니라 사람이 직접 입력한 새 메시지인지 확인.

    Anthropic Messages API는 tool_use 블록 뒤에 반드시 대응하는 tool_result가
    와야 하므로, 아무 지점에서나 잘라내면 시퀀스가 깨진다. "진짜 사용자 턴"의
    시작점에서만 잘라야 항상 유효한 시퀀스가 남는다 - run_turn()이 매 턴
    시작에 append_message(..., "user", [{"type": "text", ...}])로 만드는
    메시지가 정확히 이 지점이다."""
    if message.get("role") != "user":
        return False
    content = message.get("content")
    if not isinstance(content, list):
        return False
    return not any(isinstance(b, dict) and b.get("type") == "tool_result" for b in content)


def _compact_messages(messages: list[dict]) -> list[dict]:
    """오래된 메시지를 트리밍해서 컨텍스트가 무한정 커지지 않게 한다.

    DB에 저장하는 전체 이력(chat_repo.append_message)은 그대로 유지된다 -
    압축은 이번 API 호출에 보낼 messages 지역 변수에만 적용된다."""
    total = sum(len(json.dumps(m, ensure_ascii=False, default=str)) for m in messages)
    if total <= _COMPACT_CHAR_THRESHOLD:
        return messages

    target = _COMPACT_CHAR_THRESHOLD // 2
    running = 0
    keep_from = None
    for i in range(len(messages) - 1, -1, -1):
        running += len(json.dumps(messages[i], ensure_ascii=False, default=str))
        if running >= target and _is_real_user_turn(messages[i]):
            keep_from = i
            break

    if not keep_from:
        return messages  # 안전한 절단 지점을 못 찾음 - 자르지 않음

    dropped = keep_from
    kept = list(messages[keep_from:])
    notice = {
        "type": "text",
        "text": f"[참고: 이전 대화 {dropped}개 메시지는 컨텍스트 절약을 위해 생략되었습니다.]",
    }
    kept[0] = {**kept[0], "content": [notice] + list(kept[0]["content"])}
    return kept


async def run_turn(
    *, user_id: str, conversation_id: str, user_text: str, graph: Any
) -> AsyncIterator[dict]:
    """사용자 메시지 하나를 처리하고, WebSocket으로 보낼 이벤트를 순서대로 yield한다.

    이벤트 형태:
      {"type": "text_delta", "text": ...}
      {"type": "tool_call", "name": ..., "input": ...}
      {"type": "tool_result", "name": ..., "result": ...}
      {"type": "done"}

    client.messages.create()(비스트리밍) 대신 client.messages.stream()을 쓴다 -
    비스트리밍은 모델이 응답 전체(설명 텍스트 + 툴 호출 JSON)를 다 만들 때까지
    프론트엔드가 아무 신호도 못 받는다. 실사용 중 "첨부 후 반응이 없다",
    "왜 이렇게 느린지 모르겠다"는 두 피드백 다 이 지점이 원인이었다 - 실제
    총 소요시간은 크게 다르지 않아도, 첫 토큰이 오기까지의 체감 시간이
    스트리밍에서 훨씬 짧다. text_stream은 text 타입 콘텐츠 블록의 델타만
    주므로(tool_use 파라미터의 input_json_delta는 별도) 툴 호출 자체는
    지금처럼 get_final_message()로 받은 완성된 메시지에서 그대로 처리한다."""
    chat_repo.append_message(conversation_id, "user", [{"type": "text", "text": user_text}])

    history = chat_repo.load_history(conversation_id)
    messages = [{"role": m["role"], "content": m["content"]} for m in history]

    client = anthropic.AsyncAnthropic(timeout=60.0)

    while True:
        messages = _compact_messages(messages)
        async with client.messages.stream(
            model=MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=chat_tools.TOOLS,
            messages=messages,
        ) as stream:
            async for text in stream.text_stream:
                yield {"type": "text_delta", "text": text}
            response = await stream.get_final_message()

        assistant_content = [block.model_dump() for block in response.content]
        chat_repo.append_message(conversation_id, "assistant", assistant_content)
        messages.append({"role": "assistant", "content": assistant_content})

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
                user_text=user_text,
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


def _build_checkin_trigger_text(gaps: list[str]) -> str:
    gaps_line = f"\n\n원장에서 지금 부족한 부분: {'; '.join(gaps[:3])}" if gaps else ""
    return (
        "[시스템: 능동적 체크인 - 사용자가 먼저 말을 건 게 아니라, 원장이 오래 "
        "갱신되지 않아 에이전트가 먼저 말을 거는 상황입니다.]"
        f"{gaps_line}"
    )


async def maybe_checkin(*, user_id: str, conversation_id: str, graph: Any) -> AsyncIterator[dict]:
    """WebSocket 연결 직후, 사용자가 아무 말도 하기 전에 에이전트가 먼저 말을
    걸어야 하는 상황인지 확인하고, 맞으면 run_turn()에 위임한다.

    새 코드 경로를 만들지 않고 run_turn()을 그대로 재사용한다 - 합성 트리거
    텍스트도 다른 사용자 턴과 똑같이 chat_repo.append_message(..., "user", ...)
    로 저장되므로 _compact_messages()의 _is_real_user_turn() 불변식이 안
    깨지고, 프론트엔드(ChatWindow.tsx)는 애초에 "사용자가 뭘 보냈는지"를
    서버로부터 받지 않고 자기가 보낸 걸 로컬에만 렌더링하므로 - text_delta/
    tool_call/tool_result/done 이벤트만 오가는 기존 프로토콜 그대로 프론트
    수정 없이 렌더링된다.

    게이트 순서 (하나라도 실패하면 즉시 반환, run_turn 호출 없음):
      1. 원장이 비어있지 않음 (아직 부트스트랩 인터뷰도 안 한 사용자에게
         체크인은 의미 없음 - is_ledger_effectively_empty 재사용).
      2. Profile.updated_at이 CHECKIN_THRESHOLD_DAYS보다 오래됨 (아직도
         물어볼 만큼 오래됐는가).
      3. CheckinState.last_checkin_at이 CHECKIN_COOLDOWN_HOURS보다 오래됨
         (재알림 쿨다운 - updated_at만 보면 사용자가 체크인을 무시할 때마다
         새로고침=새 대화 때마다 계속 다시 물어보는 버그가 생긴다).
      4. 이 conversation_id에 아직 메시지가 하나도 없음 (지금은 새로고침마다
         새 빈 세션이 생겨서 항상 참이지만, 나중에 세션 재사용이 생겨도
         진행 중인 대화 중간에 체크인이 끼어들지 않게 하는 안전장치)."""
    ledger = profile_repo.get_ledger(user_id)
    if is_ledger_effectively_empty(ledger):
        return

    updated_at = profile_repo.get_profile_updated_at(user_id)
    if updated_at is None:
        return
    now = datetime.now(timezone.utc)
    if now - updated_at < timedelta(days=CHECKIN_THRESHOLD_DAYS):
        return

    last_checkin_at = profile_repo.get_last_checkin_at(user_id)
    if last_checkin_at is not None and now - last_checkin_at < timedelta(hours=CHECKIN_COOLDOWN_HOURS):
        return

    if chat_repo.load_history(conversation_id):
        return

    profile_repo.mark_checkin_sent(user_id)
    trigger_text = _build_checkin_trigger_text(find_ledger_gaps(ledger))
    async for event in run_turn(
        user_id=user_id, conversation_id=conversation_id, user_text=trigger_text, graph=graph
    ):
        yield event


def _build_onboarding_trigger_text() -> str:
    return (
        "[시스템: 신규 가입 온보딩 - 사용자가 방금 회원가입을 마쳤고, "
        "아직 프로필(career ledger)이 비어 있습니다. 사용자가 먼저 말을 건 게 "
        "아니라 에이전트가 먼저 온보딩을 시작하는 상황입니다.]"
    )


async def maybe_onboard(*, user_id: str, conversation_id: str, graph: Any) -> AsyncIterator[dict]:
    """WebSocket 연결 직후, 원장이 완전히 비어있고 이 대화에 메시지가 없으면
    부트스트랩 인터뷰(update_profile)를 자동으로 시작한다.

    maybe_checkin()과 게이트 조건이 상호 배타적이다 - maybe_checkin()의 1번
    게이트가 "원장이 비어있지 않음"이므로, 원장이 비어있으면 maybe_checkin()
    은 이미 아무것도 안 하고 반환한다. 여기서는 그 반대(비어있음)를 게이트로
    쓴다 - routers/chat.py의 chat_ws()가 둘 다 순서대로 호출해도 최대 하나만
    실제로 이벤트를 낸다.

    부수 효과(의도된 것): 신규 가입자뿐 아니라 data/app.db를 처음 만들 때
    시딩되는 SEED_USER_EMAIL 유저도 원장이 비어있으면 똑같이 온보딩이 자동
    시작된다 - 별도 코드 경로를 안 만든 데서 나오는 자연스러운 결과."""
    ledger = profile_repo.get_ledger(user_id)
    if not is_ledger_effectively_empty(ledger):
        return
    if chat_repo.load_history(conversation_id):
        return

    trigger_text = _build_onboarding_trigger_text()
    async for event in run_turn(
        user_id=user_id, conversation_id=conversation_id, user_text=trigger_text, graph=graph
    ):
        yield event
