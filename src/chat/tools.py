"""채팅 오케스트레이터가 호출하는 툴 정의 + 디스패치.

cli.py의 커맨드들을 자연어 채팅으로 옮긴 것 - 각 툴은 Stage 1~3에서 이미 만든
함수를 그대로 호출한다 (새 로직을 만들지 않음, writer.ANALYSIS_TOOL과 같은
tool-use 패턴). 툴 디스패치는 같은 프로세스 내 직접 함수 호출이다 (내부 HTTP
없음).

경계 조건 (CLAUDE.md 4대 원칙 + 이번 세션에서 좁힌 크롤링 원칙 범위를 그대로
반영, src/chat/orchestrator.py의 시스템 프롬프트에도 명시됨):
- approve_batch/skip_items만 drafted 상태를 바꿀 수 있고, 반드시
  ingest_graph.resume_ingest()를 거친다 (상태 직접 수정 없음).
- run_executor의 dry_run 기본값은 True. **`dry_run=false`는 모델이 만든
  tool_input만 믿지 않고, 이번 턴에 사람이 실제로 입력한 원문
  (`user_text`)에 명시적 확인 문구가 있는지를 코드로 직접 검사한다**
  (`_user_confirmed_live_submission()`) - 2026-08-17 learn-claude-code의
  s03(권한) 챕터 "안전장치를 모델 신뢰에만 맡기면 안 된다"를 참고해
  추가한 코드 레벨 게이트. 확인 문구가 없으면 조용히 실패시키지 않고
  dry-run으로 강등해서 실행하고 `warning`을 결과에 담아 돌려준다.
- search_jobs/open_job_posting은 그 턴에 사용자가 명시적으로 요청했을 때만
  호출되어야 한다 - 오케스트레이터가 스스로 반복 호출하면 안 된다.

위험한 툴 실행 전 체크(`_user_confirmed_live_submission` 같은)는 지금은
`run_executor` 분기 상단에서 직접 호출하는 방식으로만 있다 - 위험한 툴이
하나뿐이라 별도 훅 레지스트리(PreToolUse 이벤트 목록 등)를 만들진 않았다.
나중에 이런 체크가 필요한 툴이 늘어나면(예: 프로필 삭제 같은 되돌리기
힘든 툴) 이름 있는 `_check_*` 함수를 분기 상단에서 호출하는 이 패턴을
레지스트리로 승격하는 걸 고려하라.
"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

from ..agents import executor as executor_agent
from ..agents import negotiation_writer
from ..async_utils import run_in_fresh_thread
from ..db import profile_repo, queue_repo
from ..graphs import executor_graph, ingest_graph
from ..profile_schema import find_ledger_gaps, render_ledger_as_text
from .. import resume_ingest
from . import browser_explore, profile_interview

TOOLS: list[dict] = [
    {
        "name": "add_jd",
        "description": (
            "채용공고(JD) 하나를 분석해서 초안을 만들고 대기열에 drafted 상태로 추가합니다. "
            "url, raw_text 중 하나는 반드시 있어야 합니다. 아직 지원은 나가지 않습니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "JD 페이지 URL"},
                "raw_text": {"type": "string", "description": "사용자가 붙여넣은 JD 본문"},
                "platform_hint": {"type": "string", "description": "플랫폼 힌트 (예: wanted)"},
            },
        },
    },
    {
        "name": "list_queue",
        "description": "대기열 항목을 상태/플랫폼으로 필터링해서 조회합니다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "drafted/approved/submitted/failed/skipped 중 하나 (생략 가능)",
                },
                "platform": {"type": "string", "description": "플랫폼 이름 (생략 가능)"},
            },
        },
    },
    {
        "name": "approve_batch",
        "description": (
            "drafted 상태 항목들을 approved로 승인합니다. 이게 유일한 배치 승인 게이트입니다 - "
            "사용자가 명시적으로 승인 의사를 밝혔을 때만 호출하세요. ids를 생략하면 drafted 전부를 승인합니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "승인할 항목 id 목록 (생략하면 drafted 전부)",
                },
            },
        },
    },
    {
        "name": "skip_items",
        "description": "drafted 상태 항목들을 skipped로 표시합니다 (지원 안 함).",
        "input_schema": {
            "type": "object",
            "properties": {
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "건너뛸 항목 id 목록",
                },
            },
            "required": ["ids"],
        },
    },
    {
        "name": "run_executor",
        "description": (
            "approved 상태 항목들을 플랫폼별로 병렬 제출합니다. dry_run=true(기본값)이면 "
            "실제 제출 버튼은 누르지 않고 스크린샷만 남깁니다. dry_run=false는 사용자가 "
            "dry-run 결과를 확인하고 명시적으로 실제 제출을 요청했을 때만 쓰세요 - 사용자가 "
            "이번 턴에 '진짜로 제출해줘' 같은 확인 문구를 직접 입력하지 않았다면 dry_run=false "
            "로 호출해도 코드가 자동으로 dry-run으로 되돌립니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "platforms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "특정 플랫폼만 (생략하면 승인된 항목이 있는 플랫폼 전부)",
                },
                "dry_run": {"type": "boolean", "description": "기본 true. 실제 제출은 false."},
            },
        },
    },
    {
        "name": "start_login",
        "description": (
            "특정 플랫폼 로그인을 위해 브라우저 창을 띄웁니다. 사용자가 그 창에서 로그인을 "
            "마치면 confirm_login을 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"platform": {"type": "string", "description": "플랫폼 이름 (예: wanted)"}},
            "required": ["platform"],
        },
    },
    {
        "name": "confirm_login",
        "description": "사용자가 브라우저에서 로그인을 마쳤다고 확인했을 때 호출해 세션을 저장합니다.",
        "input_schema": {
            "type": "object",
            "properties": {"token": {"type": "string", "description": "start_login이 반환한 토큰"}},
            "required": ["token"],
        },
    },
    {
        "name": "update_profile",
        "description": (
            "마스터 프로필 인터뷰를 진행합니다. 사용자가 프로필을 만들거나 갱신하고 싶다고 "
            "하면 answer 없이 호출해서 첫 질문을 받으세요. 결과의 question을 사용자에게 그대로 "
            "물어보고, 사용자가 답하면 그 답을 answer로 넣어 다시 호출하세요. done이 true가 되면 "
            "저장이 끝난 것입니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "answer": {
                    "type": "string",
                    "description": "직전 질문에 대한 사용자 답변 (첫 호출은 생략)",
                }
            },
        },
    },
    {
        "name": "update_profile_freeform",
        "description": (
            "사용자가 대화 중 자연스럽게 언급한 새 커리어 정보(예: '최근에 승진했어', "
            "'이 프로젝트에서 Redis도 썼어')를 프로필(career ledger)에 반영합니다. "
            "JD 분석 결과의 gaps를 사용자가 채워줬을 때도 이 툴을 쓰세요. update_profile은 "
            "최초 인터뷰 전용이고, 이 툴은 그 이후 아무 때나 쓰는 수시 업데이트용입니다. "
            "사용자가 실제로 말한 내용만 반영하고, 스스로 정보를 지어내 호출하지 마세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "프로필에 반영할 새 정보 원문"}},
            "required": ["text"],
        },
    },
    {
        "name": "profile_status",
        "description": (
            "현재 프로필(career ledger)의 요약과 부족한 점(gaps)을 조회합니다. 사용자가 "
            "'내 프로필 뭐가 부족해?' 같은 질문을 하면 쓰세요."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "import_resume_from_url",
        "description": (
            "사용자가 이력서가 있는 URL(개인 사이트, PDF/DOCX 링크 등)을 알려주면 그 내용을 "
            "읽어서 프로필(career ledger)에 반영합니다. 사용자가 명시적으로 URL을 주며 "
            "이력서를 가져와달라고 요청했을 때만 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "이력서 URL"}},
            "required": ["url"],
        },
    },
    {
        "name": "search_jobs",
        "description": (
            "사용자가 이번 턴에 명시적으로 요청했을 때만 호출하세요 (예: '원티드에서 백엔드 "
            "찾아줘'). 지정한 플랫폼에서 저장된 로그인 세션으로 브라우저를 열어 사람처럼 검색해 "
            "후보 공고 목록을 찾습니다. 스스로 반복 호출하거나 요청 없이 먼저 찾지 마세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "platform": {"type": "string", "description": "플랫폼 이름 (예: wanted)"},
                "query": {"type": "string", "description": "검색어 (예: 백엔드 개발자)"},
            },
            "required": ["platform", "query"],
        },
    },
    {
        "name": "generate_negotiation_brief",
        "description": (
            "현재 직장에서의 연봉협상/승진 논의에 쓸 근거 자료를 원장(career ledger)에서 "
            "뽑아 생성합니다. 이직용 JD 매칭(add_jd)과는 다른 결과물입니다 - 사용자가 "
            "'연봉협상 자료 만들어줘', '승진 어필할 만한 내용 정리해줘' 같은 요청을 했을 "
            "때만 호출하세요."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "focus": {
                    "type": "string",
                    "description": "특별히 강조하고 싶은 기간/프로젝트 (생략 가능)",
                },
            },
        },
    },
    {
        "name": "open_job_posting",
        "description": (
            "특정 공고 URL을 실제 브라우저로 열어 본문을 읽어옵니다 (JS 렌더링/로그인벽 때문에 "
            "일반 텍스트 추출이 실패할 때 대체 경로)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "공고 URL"}},
            "required": ["url"],
        },
    },
]


_LIVE_CONFIRMATION_PHRASES = [
    "진짜로 제출",
    "정말로 제출",
    "실제로 제출",
    "진짜 제출",
    "정말 제출",
    "실제 제출",
]


def _user_confirmed_live_submission(user_text: str) -> bool:
    """이번 턴에 사람이 실제로 입력한 원문(user_text)에 명시적 확인 문구가 있는지 확인.

    tool_input(모델이 만든 값)을 신뢰하는 대신, 모델이 조작할 수 없는 원문
    텍스트를 코드로 직접 검사한다 - "안전장치를 모델 신뢰에만 맡기면 안
    된다"는 원칙의 최소 구현."""
    return any(phrase in user_text for phrase in _LIVE_CONFIRMATION_PHRASES)


async def dispatch(
    name: str, tool_input: dict, *, user_id: str, conversation_id: str, graph: Any, user_text: str
) -> dict:
    if name == "add_jd":
        if not tool_input.get("url") and not tool_input.get("raw_text"):
            return {"error": "url 또는 raw_text 중 하나는 있어야 합니다."}
        jd_input = {k: v for k, v in tool_input.items() if v}
        item_id = await ingest_graph.start_ingest(graph, user_id, jd_input)
        return queue_repo.get_item(item_id)

    if name == "list_queue":
        return {
            "items": queue_repo.list_items(
                user_id, status=tool_input.get("status"), platform=tool_input.get("platform")
            )
        }

    if name == "approve_batch":
        ids: Optional[list[str]] = tool_input.get("ids")
        if ids:
            candidates = [queue_repo.get_item(i) for i in ids]
            target_ids = [
                c["id"] for c in candidates if c and c["user_id"] == user_id and c["status"] == "drafted"
            ]
        else:
            target_ids = [i["id"] for i in queue_repo.list_items(user_id, status="drafted")]
        await asyncio.gather(*[ingest_graph.resume_ingest(graph, i, "approved") for i in target_ids])
        return {"approved": target_ids}

    if name == "skip_items":
        candidates = [queue_repo.get_item(i) for i in tool_input.get("ids", [])]
        target_ids = [
            c["id"] for c in candidates if c and c["user_id"] == user_id and c["status"] == "drafted"
        ]
        await asyncio.gather(*[ingest_graph.resume_ingest(graph, i, "skipped") for i in target_ids])
        return {"skipped": target_ids}

    if name == "run_executor":
        requested_dry_run = tool_input.get("dry_run", True)
        if not requested_dry_run and not _user_confirmed_live_submission(user_text):
            results = await executor_graph.run_executor(
                user_id, platforms=tool_input.get("platforms"), dry_run=True
            )
            return {
                "results": results,
                "warning": (
                    "실제 제출(dry_run=false)은 사용자가 이번 턴에 '진짜로 제출해줘' 같은 "
                    "확인 문구를 직접 입력했을 때만 허용됩니다. 이번 요청은 dry-run으로 "
                    "강등되어 실행되었습니다."
                ),
            }
        results = await executor_graph.run_executor(
            user_id, platforms=tool_input.get("platforms"), dry_run=requested_dry_run
        )
        return {"results": results}

    if name == "start_login":
        token, login_url = await run_in_fresh_thread(
            executor_agent.start_login, user_id, tool_input["platform"]
        )
        return {"token": token, "login_url": login_url}

    if name == "confirm_login":
        try:
            path = await run_in_fresh_thread(executor_agent.confirm_login, tool_input["token"])
        except ValueError as exc:
            return {"error": str(exc)}
        return {"storage_state_path": path}

    if name == "update_profile":
        return await profile_interview.advance(user_id, conversation_id, tool_input.get("answer"))

    if name == "update_profile_freeform":
        return await profile_interview.merge_freeform(user_id, tool_input["text"])

    if name == "profile_status":
        ledger = profile_repo.get_ledger(user_id)
        return {"rendered_text": render_ledger_as_text(ledger), "gaps": find_ledger_gaps(ledger)}

    if name == "import_resume_from_url":
        try:
            text = await asyncio.to_thread(resume_ingest.fetch_resume_text_from_url, tool_input["url"])
        except Exception as exc:  # noqa: BLE001 - 네트워크/파싱 실패를 사용자에게 그대로 알려줌
            return {"error": f"이력서 URL을 가져오지 못했습니다: {exc}"}
        return await profile_interview.merge_freeform(user_id, text)

    if name == "search_jobs":
        return await run_in_fresh_thread(
            browser_explore.search_jobs, user_id, tool_input["platform"], tool_input["query"]
        )

    if name == "generate_negotiation_brief":
        return await negotiation_writer.generate_negotiation_brief(user_id, tool_input.get("focus"))

    if name == "open_job_posting":
        return await run_in_fresh_thread(browser_explore.open_job_posting, user_id, tool_input["url"])

    return {"error": f"알 수 없는 툴: {name}"}
