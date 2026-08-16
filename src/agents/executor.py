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

로그인 흐름 두 가지:
  - CLI 흐름: login() → blocking input() → 세션 저장 (로컬 단일 사용자)
  - 웹 API 흐름: start_login() → (사용자가 브라우저에서 로그인) → confirm_login()
    (비동기 start/confirm 방식 - 원격/멀티세션용)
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
    """두 URL이 사실상 같은 페이지인지 확인한다 (쿼리스트링/해시는 무시).

    로그인 성공 여부를 완벽하게 검증할 방법은 없다 (플랫폼마다 로그인 성공
    표식이 다르고, 아직 셀렉터를 검증하지 않았음 - wanted.py와 같은 미검증
    추정치 범주). 최소한의 안전장치로 "여전히 로그인 페이지에 머물러 있는가"만
    확인한다 - 로그인에 성공하면 보통 다른 페이지로 리다이렉트되기 때문에,
    아직 로그인 페이지 그대로라면 사용자가 실제로 로그인하지 않고 확인만 누른
    것일 가능성이 높다.

    Args:
        url_a: 비교 대상 URL A.
        url_b: 비교 대상 URL B.

    Returns:
        scheme + netloc + path(trailing slash 제거)가 모두 같으면 True.
    """
    a, b = urlsplit(url_a), urlsplit(url_b)
    return (a.scheme, a.netloc, a.path.rstrip("/")) == (b.scheme, b.netloc, b.path.rstrip("/"))


def login(user_id: str, platform: str) -> None:
    """헤드풀 브라우저를 띄워서 사용자가 직접 로그인하게 하고, 세션을 저장한다.

    CLI 전용의 블로킹 input() 흐름이다. 로컬 관리자용 단일 세션에는 이 방식이
    더 단순해서 그대로 유지한다. 웹 서비스(FastAPI)는 start_login() / confirm_login()
    의 async start/confirm 방식을 쓴다. (계획 문서에서 "의도된 중복"이라고 명시한
    부분 - 원격/멀티세션용 프로토콜을 로컬 CLI에 억지로 씌울 이유가 없다.)

    사용자가 Enter를 누를 때마다 현재 URL이 로그인 페이지와 동일한지 확인하고,
    리다이렉트가 감지되면 storage_state를 파일로 저장한 뒤 브라우저를 닫는다.

    Args:
        user_id:  현재 애플리케이션에 로그인된 사용자 ID.
                  어댑터가 storage_state 경로를 사용자별로 분리할 때 쓴다.
        platform: 로그인할 플랫폼 식별자 (예: "wanted", "linkedin").
                  ``get_adapter()``가 인식하는 값이어야 한다.

    Returns:
        None. 성공 시 storage_state 파일이 디스크에 기록된다.

    Raises:
        KeyError: platform이 등록되지 않은 어댑터인 경우.
    """
    adapter = get_adapter(platform, user_id=user_id)
    with sync_playwright() as p:
        # 헤드풀(headless=False) 모드로 실제 브라우저 창을 띄운다.
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(adapter.login_url())

        # 사용자가 Enter를 누를 때마다 URL을 확인해 로그인 완료 여부를 판단한다.
        while True:
            input(
                f"\n[{platform}] 브라우저에서 로그인을 마친 뒤, 이 터미널로 돌아와서 Enter를 누르세요...\n"
            )
            if _same_page(page.url, adapter.login_url()):
                # 아직 로그인 페이지 - 사용자에게 재시도 안내
                print("아직 로그인 페이지에 머물러 있는 것 같습니다. 실제로 로그인을 마친 뒤 다시 Enter를 눌러주세요.")
                continue
            break  # 리다이렉트 감지 → 로그인 완료로 간주

        # 현재 컨텍스트의 쿠키/로컬스토리지를 JSON 파일로 저장한다.
        context.storage_state(path=str(adapter.storage_state_path))
        browser.close()

    print(f"세션 저장 완료: {adapter.storage_state_path}")


def start_login(user_id: str, platform: str) -> tuple[str, str]:
    """헤드풀 브라우저를 띄우고 즉시 반환한다 (login()과 달리 blocking input()이 없다).

    FastAPI 라우트가 run_in_fresh_thread로 호출한다. 반환된 token을 웹 UI가
    보관하고 있다가, 사용자가 브라우저에서 로그인을 마치면 confirm_login(token)을
    호출해 세션을 저장한다.

    브라우저는 이 호출 하나로 끝나지 않고 confirm_login()까지(수 초~수십 분 뒤,
    완전히 별개의 HTTP 요청으로) 살아있어야 한다. Playwright 객체는 자신을 만든
    스레드에서만 조작 가능하므로, 로그인 전용 LoginWorker(전담 스레드)를 하나
    띄우고 그 안에서 브라우저를 연다. confirm_login()도 같은 워커에 작업을
    제출해서 항상 같은 스레드에서 Playwright를 건드리게 한다
    (src/chat/login_sessions.py 참고).

    Args:
        user_id:  현재 애플리케이션에 로그인된 사용자 ID.
        platform: 로그인할 플랫폼 식별자 (예: "wanted", "linkedin").

    Returns:
        (token, login_url) 튜플.
        - token:     confirm_login() 호출 시 세션을 식별하는 불투명 문자열.
        - login_url: 사용자가 실제로 로그인해야 하는 플랫폼 URL (웹 UI가
                     사용자에게 안내하거나 자동으로 열 때 쓴다).

    Raises:
        KeyError: platform이 등록되지 않은 어댑터인 경우.
    """
    adapter = get_adapter(platform, user_id=user_id)

    # LoginWorker: Playwright 브라우저를 단일 전담 스레드에서 관리하는 워커.
    # Playwright는 생성한 스레드 밖에서 조작할 수 없으므로 필수적이다.
    worker = login_sessions.LoginWorker()

    def _open() -> tuple:
        """워커 스레드 안에서 브라우저를 열고 로그인 페이지로 이동한다."""
        playwright = sync_playwright().start()
        browser = playwright.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(adapter.login_url())
        return playwright, browser, context, page

    # 워커 스레드에서 브라우저를 열고, 반환된 객체들을 세션 레지스트리에 등록한다.
    playwright, browser, context, page = worker.submit(_open)
    token = login_sessions.register(user_id, platform, worker, playwright, browser, context, page)
    return token, adapter.login_url()


def confirm_login(token: str) -> str:
    """사용자가 브라우저에서 로그인을 마쳤다고 확인했을 때 호출한다.

    storage_state를 파일로 저장하고 브라우저를 닫는다. start_login()이 브라우저를
    연 것과 동일한 워커 스레드에 작업을 제출하므로 스레드 안전성이 보장된다.

    아직 로그인 페이지 그대로라면 실제로 로그인하지 않고 확인만 누른 것으로
    보고 ValueError를 던진다. 이때는 토큰을 pop하지 않아서 같은 토큰으로
    다시 confirm_login()을 호출할 수 있다 (login_sessions.peek 참고).

    Args:
        token: start_login()이 반환한 세션 식별 토큰.

    Returns:
        저장된 storage_state 파일의 절대 경로 문자열.

    Raises:
        ValueError: token이 유효하지 않거나 이미 처리된 경우.
        ValueError: 사용자가 아직 로그인 페이지에 머물러 있는 경우.
    """
    # 토큰을 pop하지 않고 먼저 peek로 조회한다.
    # 로그인이 아직 완료되지 않은 경우 토큰을 보존해 재시도를 허용하기 위함이다.
    pending = login_sessions.peek(token)
    if pending is None:
        raise ValueError("유효하지 않거나 이미 처리된 로그인 토큰입니다.")

    adapter = get_adapter(pending.platform, user_id=pending.user_id)

    # 현재 브라우저 URL을 워커 스레드에서 읽어온다 (스레드 안전).
    current_url = pending.worker.submit(lambda: pending.page.url)
    if _same_page(current_url, adapter.login_url()):
        # 리다이렉트가 없으면 로그인 미완료 - 에러만 던지고 토큰은 유지한다.
        raise ValueError(
            "아직 로그인 페이지에 머물러 있습니다. 열린 브라우저 창에서 실제로 로그인을 "
            "마친 뒤(로그인 후 다른 페이지로 넘어간 게 보이면) 다시 확인해주세요."
        )

    # 로그인 완료 확인 후 토큰을 레지스트리에서 제거한다.
    login_sessions.pop(token)

    def _finish() -> None:
        """워커 스레드 안에서 storage_state 저장 → 브라우저 닫기 → Playwright 종료."""
        pending.context.storage_state(path=str(adapter.storage_state_path))
        pending.browser.close()
        pending.playwright.stop()

    # 작업을 워커에 제출하고 완료를 기다린 뒤 워커 스레드를 정리한다.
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
    """approved 상태인 큐 항목들을 순서대로 처리한다.

    각 항목마다 독립된 브라우저 컨텍스트를 열고 해당 플랫폼 어댑터의
    fill_and_submit()을 실행한다. 항목 하나가 실패해도 나머지 항목 처리는
    계속된다 (개별 건 실패가 전체 배치를 중단하지 않도록).

    Args:
        user_id:          현재 애플리케이션에 로그인된 사용자 ID.
        platform:         처리할 플랫폼 필터. 지정하면 해당 플랫폼 항목만 처리하고,
                          None이면 모든 플랫폼의 approved 항목을 전부 처리한다.
                          PlatformAgent.run_cycle()이 플랫폼별로 호출해 동시 실행 시
                          같은 항목을 중복 처리하는 일을 방지한다.
        resume_file_path: 이력서 파일 경로. 어댑터가 파일 첨부 기능을 지원할 때
                          사용한다. None이면 첨부 없이 진행한다.
        dry_run:          True(기본값)이면 폼을 채우기만 하고 최종 제출 버튼은 누르지
                          않는다. False(--live 플래그)일 때만 실제 지원이 완료된다.
                          처음 사용 시 반드시 dry_run=True로 스크린샷을 확인할 것.
        headless:         True(기본값)이면 브라우저 창을 표시하지 않는다. 디버깅 시
                          False로 설정해 실제 브라우저 동작을 확인할 수 있다.

    Returns:
        처리 결과 딕셔너리의 리스트. 각 항목은 다음 키를 포함한다:
        - ``item_id``  (str):  큐 항목 ID.
        - ``platform`` (str):  플랫폼 식별자.
        - ``success``  (bool): 성공 여부.
        - ``message``  (str):  결과 메시지 또는 예외 내용.
        - ``screenshot_path`` (str | None): 스크린샷 파일 경로 (어댑터가 지원하는 경우).

    Note:
        - 저장된 로그인 세션(storage_state)이 없는 항목은 건너뛰고 경고를 출력한다.
        - dry_run=False이고 성공한 항목은 DB에서 'submitted'로 마킹된다.
        - 실패한 항목은 DB에서 'failed'로 마킹되고 에러 메시지가 기록된다.
    """
    items = queue_repo.list_items(user_id, status="approved", platform=platform)

    # 로그 메시지 앞에 플랫폼 태그를 붙여 멀티 플랫폼 동시 실행 시 구분하기 쉽게 한다.
    log_prefix = f"[{platform}]" if platform else ""
    if not items:
        print(f"{log_prefix} 승인된(approved) 항목이 없습니다.".strip())
        return []

    results = []
    with sync_playwright() as p:
        for item in items:
            adapter = get_adapter(item["platform"], user_id=user_id)

            # 저장된 로그인 세션이 없으면 지원 자체가 불가능하므로 건너뛴다.
            if not adapter.has_saved_session():
                print(
                    f"{log_prefix} [{item['id']}] {item['platform']} 로그인 세션이 없습니다. "
                    f"먼저 `python cli.py login {item['platform']}` 을 실행하세요. 건너뜁니다."
                )
                continue

            # 항목마다 독립된 브라우저 컨텍스트를 사용한다.
            # storage_state로 이전에 저장한 쿠키/세션을 복원해 로그인 상태로 시작한다.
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
                # 성공/실패 여부와 무관하게 브라우저는 항상 닫는다.
                browser.close()

            # DB 상태 업데이트: dry_run이 아닌 실제 제출 성공만 submitted로 마킹한다.
            if result["success"] and not dry_run:
                queue_repo.mark_submitted(item["id"])
            elif not result["success"]:
                queue_repo.mark_failed(item["id"], result["message"])

            print(f"{log_prefix} [{item['id']}] {item['company']} / {item['job_title']}: {result['message']}")
            results.append({"item_id": item["id"], "platform": item["platform"], **result})

    return results
