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
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

from ..chat import login_sessions
from ..db import queue_repo
from ..platforms import jobkorea, linkedin, saramin, wanted  # noqa: F401  (import만으로 어댑터 등록됨)
from ..platforms.base import get_adapter


def _same_page(url_a: str, url_b: str) -> bool:
    """두 URL이 사실상 같은 페이지인지 (쿼리스트링/해시는 무시하고 비교).

    로그인 성공 여부를 완벽하게 검증할 방법은 없다 (플랫폼마다 로그인 성공
    표식이 다르고, 아직 셀렉터를 검증하지 않았음 - wanted.py와 같은 미검증
    추정치 범주). 최소한의 안전장치로 "여전히 로그인 페이지에 머물러 있는가"만
    확인한다 - 로그인에 성공하면 보통 다른 페이지로 리다이렉트되기 때문에,
    아직 로그인 페이지 그대로라면 사용자가 실제로 로그인하지 않고 확인만 누른
    것일 가능성이 높다."""
    a, b = urlsplit(url_a), urlsplit(url_b)
    return (a.scheme, a.netloc, a.path.rstrip("/")) == (b.scheme, b.netloc, b.path.rstrip("/"))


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
        while True:
            input(
                f"\n[{platform}] 브라우저에서 로그인을 마친 뒤, 이 터미널로 돌아와서 Enter를 누르세요...\n"
            )
            if _same_page(page.url, adapter.login_url()):
                print("아직 로그인 페이지에 머물러 있는 것 같습니다. 실제로 로그인을 마친 뒤 다시 Enter를 눌러주세요.")
                continue
            break
        context.storage_state(path=str(adapter.storage_state_path))
        browser.close()
    print(f"세션 저장 완료: {adapter.storage_state_path}")


def start_login(user_id: str, platform: str) -> tuple[str, str]:
    """헤드풀 브라우저를 띄우고 즉시 반환한다 (login()과 달리 blocking input()이
    없다) - FastAPI 라우트가 run_in_fresh_thread로 호출한다. 반환값은
    (token, login_url). 사용자가 그 브라우저 창에서 로그인을 마치면 웹 UI가
    confirm_login(token)을 호출해 세션을 저장한다.

    브라우저는 이 호출 하나로 끝나지 않고 confirm_login()까지(수 초~수십 분 뒤,
    완전히 별개의 요청으로) 살아있어야 한다. Playwright 객체는 자신을 만든
    스레드에서만 조작 가능하므로, 로그인 전용 LoginWorker(전담 스레드)를 하나
    띄우고 그 안에서 브라우저를 연다 - confirm_login()도 같은 워커에 작업을
    제출해서 항상 같은 스레드에서 Playwright를 건드리게 한다
    (src/chat/login_sessions.py 참고)."""
    adapter = get_adapter(platform, user_id=user_id)
    worker = login_sessions.LoginWorker()

    def _open() -> tuple:
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(adapter.login_url())
        return playwright, browser, context, page

    playwright, browser, context, page = worker.submit(_open)
    token = login_sessions.register(user_id, platform, worker, playwright, browser, context, page)
    return token, adapter.login_url()


def confirm_login(token: str) -> str:
    """사용자가 브라우저에서 로그인을 마쳤다고 확인했을 때 호출. storage_state를
    저장하고 브라우저를 닫는다. 반환값은 저장된 storage_state 경로.

    아직 로그인 페이지 그대로라면(_same_page) 실제로 로그인하지 않고 확인만
    누른 것으로 보고 에러를 던진다 - 이때는 토큰을 pop하지 않아서 같은 토큰으로
    다시 확인할 수 있다 (login_sessions.peek 참고). 실제 storage_state 저장/닫기는
    start_login()이 브라우저를 연 것과 같은 워커 스레드에 제출한다."""
    pending = login_sessions.peek(token)
    if pending is None:
        raise ValueError("유효하지 않거나 이미 처리된 로그인 토큰입니다.")

    adapter = get_adapter(pending.platform, user_id=pending.user_id)
    current_url = pending.worker.submit(lambda: pending.page.url)
    if _same_page(current_url, adapter.login_url()):
        raise ValueError(
            "아직 로그인 페이지에 머물러 있습니다. 열린 브라우저 창에서 실제로 로그인을 "
            "마친 뒤(로그인 후 다른 페이지로 넘어간 게 보이면) 다시 확인해주세요."
        )

    login_sessions.pop(token)

    def _finish() -> None:
        pending.context.storage_state(path=str(adapter.storage_state_path))
        pending.browser.close()
        pending.playwright.stop()

    pending.worker.submit(_finish)
    pending.worker.stop()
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
