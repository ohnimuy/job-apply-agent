"""플랫폼 로그인 플로우 진행 중 상태를 담아두는 인메모리 레지스트리.

executor.start_login()이 헤드풀 브라우저를 띄운 뒤 즉시 반환해야 하는데, 그
브라우저 핸들을 어딘가 살려둬야 나중에(수 초~수십 분 뒤, 완전히 별개의 요청으로
들어오는) confirm_login()이 storage_state를 저장하고 닫을 수 있다.

**핵심 제약**: Playwright의 sync API는 자신을 만든 OS 스레드에서만 조작할 수
있다 - 다른 스레드에서 건드리면 `greenlet.error: cannot switch to a different
thread`로 깨진다. 그런데 start_login()과 confirm_login()은 서로 다른 시점에
별도로 디스패치되는 두 호출이라, 매번 새 스레드를 쓰는
`src/async_utils.py`의 `run_in_fresh_thread()`를 그대로 쓰면 confirm_login()이
start_login()이 만든 브라우저를 건드릴 수 없다 (실제로 겪은 버그 - 동시성
충돌을 고치려다 이 문제를 새로 만들었었다).

그래서 로그인 하나당 `LoginWorker`(전담 스레드 + 작업 큐)를 하나 띄운다.
start_login()이 이 워커 안에서 브라우저를 열고, confirm_login()도 같은
워커에 작업을 제출해서 같은 스레드 안에서 실행되게 한다 - 두 호출을 디스패치
하는 바깥쪽 스레드(run_in_fresh_thread가 매번 새로 만드는 스레드)는 서로
달라도 되지만, 실제로 Playwright 객체를 조작하는 스레드는 항상 하나로
고정된다. 단일 프로세스 전제이고, 여러 워커/프로세스로 스케일하면 이 방식은
안 통한다 (계획 문서 리스크 #8, 헤드풀 로그인은 프론트/백엔드가 같은 머신일
때만 동작한다는 제약과 같은 종류의 로컬 전용 한계).
"""

from __future__ import annotations

import queue
import threading
import uuid
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any, Callable, Optional

from playwright.sync_api import Browser, BrowserContext, Page, Playwright


class LoginWorker:
    """로그인 하나를 전담하는 오래 사는 스레드.

    `submit()`은 동기 블로킹 호출이다 - 호출한 쪽(자신도 run_in_fresh_thread가
    띄운 별도 스레드에서 돌고 있음)이 결과를 기다리는 동안 이벤트 루프는
    막히지 않는다. 실제 Playwright 조작은 항상 이 워커의 `_thread` 안에서만
    일어난다."""

    def __init__(self) -> None:
        self._jobs: "queue.Queue[Optional[tuple]]" = queue.Queue()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:  # stop() 신호
                return
            func, args, kwargs, fut = item
            try:
                result = func(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - 호출자에게 그대로 전달
                fut.set_exception(exc)
            else:
                fut.set_result(result)

    def submit(self, func: Callable, *args, **kwargs) -> Any:
        fut: Future = Future()
        self._jobs.put((func, args, kwargs, fut))
        return fut.result()

    def stop(self) -> None:
        self._jobs.put(None)


@dataclass
class PendingLogin:
    user_id: str
    platform: str
    worker: LoginWorker
    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page


_PENDING: dict[str, PendingLogin] = {}


def register(
    user_id: str,
    platform: str,
    worker: LoginWorker,
    playwright: Playwright,
    browser: Browser,
    context: BrowserContext,
    page: Page,
) -> str:
    token = uuid.uuid4().hex
    _PENDING[token] = PendingLogin(user_id, platform, worker, playwright, browser, context, page)
    return token


def peek(token: str) -> Optional[PendingLogin]:
    """confirm_login()이 실제 로그인 여부를 확인하기 전까지는 pop하지 않는다 -
    검증에 실패하면 같은 토큰(=같은 워커, 같은 브라우저)으로 다시 시도할 수
    있어야 한다."""
    return _PENDING.get(token)


def pop(token: str) -> Optional[PendingLogin]:
    return _PENDING.pop(token, None)
