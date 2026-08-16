"""Executor Agent: 승인된(approved) 항목만 실제로 브라우저를 열어 지원합니다.

안전장치:
- DB(src/db/queue_repo.py)에서 status == 'approved' 인 것만 처리 (drafted는
  절대 건드리지 않음 - 즉 배치 승인 없이는 여기까지 아무것도 못 옵니다).
- DRY_RUN 기본값 True. 실제로 제출 버튼까지 누르게 하려면 명시적으로
  dry_run=False (CLI에서는 --live 플래그)를 줘야 합니다. 처음 몇 번은
  꼭 dry_run으로 결과 스크린샷을 확인하고 나서 live로 넘어가세요.
- 로그인은 이 코드가 대신 하지 않습니다. `login()` 함수로 브라우저를 headed로
  띄우면 사람이 직접 로그인하고, 그 세션(storage_state)만 재사용합니다.
  비밀번호를 코드나 파일에 저장하지 않습니다.
"""

from __future__ import annotations

from typing import Optional

from playwright.sync_api import sync_playwright

from ..chat import login_sessions
from ..db import queue_repo
from ..platforms import jobkorea, linkedin, saramin, wanted  # noqa: F401  (import만으로 어댑터 등록됨)
from ..platforms.base import get_adapter


def login(user_id: str, platform: str) -> None:
    """헤드풀 브라우저를 띄워서 사용자가 직접 로그인하게 하고, 세션을 저장.

    cli.py 전용의 블로킹 input() 흐름 - 로컬 관리자용 단일 세션에는 이 방식이
    더 단순해서 그대로 유지한다. 웹 서비스(FastAPI)는 아래 start_login()/
    confirm_login()의 async start/confirm 방식을 쓴다 (계획 문서에서 "의도된
    중복"이라고 명시한 부분 - 원격/멀티세션용 프로토콜을 로컬 CLI에 억지로
    씌울 이유가 없다)."""
    adapter = get_adapter(platform, user_id=user_id)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(adapter.login_url())
        input(
            f"\n[{platform}] 브라우저에서 로그인을 마친 뒤, 이 터미널로 돌아와서 Enter를 누르세요...\n"
        )
        context.storage_state(path=str(adapter.storage_state_path))
        browser.close()
    print(f"세션 저장 완료: {adapter.storage_state_path}")


def start_login(user_id: str, platform: str) -> tuple[str, str]:
    """헤드풀 브라우저를 띄우고 즉시 반환한다 (login()과 달리 blocking input()이
    없다) - FastAPI 라우트가 asyncio.to_thread로 호출한다. 반환값은
    (token, login_url). 사용자가 그 브라우저 창에서 로그인을 마치면 웹 UI가
    confirm_login(token)을 호출해 세션을 저장한다.

    브라우저 인스턴스는 이 호출 하나로 끝나지 않고 confirm_login()까지 살아있어야
    하므로, `with sync_playwright()` 대신 start()/stop()으로 직접 생명주기를
    관리하고 src/chat/login_sessions.py에 핸들을 보관해둔다."""
    adapter = get_adapter(platform, user_id=user_id)
    playwright = sync_playwright().start()
    browser = playwright.chromium.launch(headless=False)
    context = browser.new_context()
    page = context.new_page()
    page.goto(adapter.login_url())

    token = login_sessions.register(user_id, platform, playwright, browser, context)
    return token, adapter.login_url()


def confirm_login(token: str) -> str:
    """사용자가 브라우저에서 로그인을 마쳤다고 확인했을 때 호출. storage_state를
    저장하고 브라우저를 닫는다. 반환값은 저장된 storage_state 경로."""
    pending = login_sessions.pop(token)
    if pending is None:
        raise ValueError("유효하지 않거나 이미 처리된 로그인 토큰입니다.")

    adapter = get_adapter(pending.platform, user_id=pending.user_id)
    pending.context.storage_state(path=str(adapter.storage_state_path))
    pending.browser.close()
    pending.playwright.stop()
    return str(adapter.storage_state_path)


def run_approved(
    user_id: str,
    platform: Optional[str] = None,
    resume_file_path: Optional[str] = None,
    dry_run: bool = True,
    headless: bool = True,
) -> list[dict]:
    """approved 상태인 큐 항목들을 처리.

    platform을 주면 그 플랫폼 항목만 처리합니다 - PlatformAgent.run_cycle()이
    이렇게 호출해서, 여러 에이전트가 동시에 돌아도 서로 다른 플랫폼의 항목만
    건드리게 됩니다 (같은 항목을 두 에이전트가 동시에 처리하는 일은 없음).
    platform을 안 주면 기존처럼 전체를 순차 처리합니다 (하위 호환용).
    """
    items = queue_repo.list_items(user_id, status="approved", platform=platform)
    log_prefix = f"[{platform}]" if platform else ""
    if not items:
        print(f"{log_prefix} 승인된(approved) 항목이 없습니다.".strip())
        return []

    results = []
    with sync_playwright() as p:
        for item in items:
            adapter = get_adapter(item["platform"], user_id=user_id)
            if not adapter.has_saved_session():
                print(
                    f"{log_prefix} [{item['id']}] {item['platform']} 로그인 세션이 없습니다. "
                    f"먼저 `python cli.py login {item['platform']}` 을 실행하세요. 건너뜁니다."
                )
                continue

            browser = p.chromium.launch(headless=headless)
            context = browser.new_context(storage_state=str(adapter.storage_state_path))
            page = context.new_page()

            try:
                result = adapter.fill_and_submit(
                    page=page,
                    queue_item=item,
                    resume_file_path=resume_file_path,
                    dry_run=dry_run,
                )
            except Exception as exc:  # noqa: BLE001 - 개별 건 실패가 전체를 막으면 안 됨
                result = {"success": False, "message": f"예외 발생: {exc}", "screenshot_path": None}
            finally:
                browser.close()

            if result["success"] and not dry_run:
                queue_repo.mark_submitted(item["id"])
            elif not result["success"]:
                queue_repo.mark_failed(item["id"], result["message"])

            print(f"{log_prefix} [{item['id']}] {item['company']} / {item['job_title']}: {result['message']}")
            results.append({"item_id": item["id"], "platform": item["platform"], **result})

    return results
