"""잡코리아(jobkorea.co.kr) 어댑터 — 아직 스텁입니다. saramin.py와 동일한 이유로 미구현.

실제로 쓰려면 wanted.py를 참고해서 login_url과 fill_and_submit을 채워 넣으세요.
"""

from __future__ import annotations

from typing import Optional

from playwright.sync_api import Page

from .base import PlatformAdapter, register

LOGIN_URL = "https://www.jobkorea.co.kr/Login/Login_Tot.asp"


@register
class JobkoreaAdapter(PlatformAdapter):
    name = "jobkorea"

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
            "잡코리아 어댑터는 아직 구현되지 않았습니다. wanted.py를 참고해서 "
            "실제 지원 폼 셀렉터를 채워 넣어주세요."
        )
