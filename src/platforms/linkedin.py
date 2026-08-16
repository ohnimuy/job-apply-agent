"""링크드인(LinkedIn Easy Apply) 어댑터 — 아직 스텁입니다. saramin.py와 동일한 이유로 미구현.

참고: 링크드인은 자동화 탐지가 특히 엄격하고 이용약관도 까다로운 편으로
알려져 있습니다. 구현하더라도 dry-run으로 충분히 검증한 뒤 소량으로만
시도해보길 권장합니다.

실제로 쓰려면 wanted.py를 참고해서 login_url과 fill_and_submit을 채워 넣으세요.
"""

from __future__ import annotations

from typing import Optional

from playwright.sync_api import Page

from .base import PlatformAdapter, register

LOGIN_URL = "https://www.linkedin.com/login"


@register
class LinkedinAdapter(PlatformAdapter):
    name = "linkedin"

    def login_url(self) -> str:
        return LOGIN_URL

    def fill_and_submit(
        self,
        page: Page,
        queue_item: dict,
        resume_file_path: Optional[str],
        dry_run: bool,
    ) -> dict:
        raise NotImplementedError(
            "링크드인 어댑터는 아직 구현되지 않았습니다. wanted.py를 참고해서 "
            "실제 지원 폼 셀렉터를 채워 넣어주세요."
        )
