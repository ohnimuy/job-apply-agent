"""플랫폼 로그인 플로우 진행 중 상태를 담아두는 인메모리 레지스트리.

executor.start_login()이 헤드풀 브라우저를 띄운 뒤 즉시 반환해야 하는데,
그 브라우저 핸들을 어딘가 살려둬야 나중에 confirm_login()이 storage_state를
저장하고 닫을 수 있다. 단일 프로세스 전제 - 여러 워커/프로세스로 스케일하면
이 방식은 안 통한다 (계획 문서 리스크 #8, 헤드풀 로그인은 프론트/백엔드가
같은 머신일 때만 동작한다는 제약과 같은 종류의 로컬 전용 한계).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Optional

from playwright.sync_api import Browser, BrowserContext, Page, Playwright


@dataclass
class PendingLogin:
    user_id: str
    platform: str
    playwright: Playwright
    browser: Browser
    context: BrowserContext
    page: Page


_PENDING: dict[str, PendingLogin] = {}


def register(
    user_id: str,
    platform: str,
    playwright: Playwright,
    browser: Browser,
    context: BrowserContext,
    page: Page,
) -> str:
    token = uuid.uuid4().hex
    _PENDING[token] = PendingLogin(user_id, platform, playwright, browser, context, page)
    return token


def peek(token: str) -> Optional[PendingLogin]:
    """confirm_login()이 실제 로그인 여부를 확인하기 전까지는 pop하지 않는다 -
    검증에 실패하면 같은 토큰으로 다시 시도할 수 있어야 한다."""
    return _PENDING.get(token)


def pop(token: str) -> Optional[PendingLogin]:
    return _PENDING.pop(token, None)
