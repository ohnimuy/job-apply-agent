"""사람인(saramin.co.kr) 어댑터 — 아직 스텁입니다.

병렬 에이전트 구조(플랫폼별로 담당 에이전트 하나씩)가 여러 플랫폼으로
확장 가능하다는 걸 보여주기 위해 등록만 해뒀습니다. 실제 지원 폼 셀렉터는
전혀 검증되지 않았으니, 이 어댑터로 큐 항목을 approve해도 fill_and_submit이
바로 NotImplementedError를 던지고 실패 처리됩니다 (다른 플랫폼 진행을
막지는 않습니다 - 에이전트별로 독립적으로 돌기 때문).

실제로 쓰려면 wanted.py를 참고해서:
1. login_url을 사람인 로그인 페이지로 맞추고
2. 지원 폼의 실제 셀렉터를 playwright codegen으로 뽑아서
3. fill_and_submit을 구현하면 됩니다.
"""

from __future__ import annotations

from typing import Optional

from playwright.sync_api import Page

from .base import PlatformAdapter, register

LOGIN_URL = "https://www.saramin.co.kr/zf_user/auth"


@register
class SaraminAdapter(PlatformAdapter):
    name = "saramin"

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
            "사람인 어댑터는 아직 구현되지 않았습니다. wanted.py를 참고해서 "
            "실제 지원 폼 셀렉터를 채워 넣어주세요."
        )
