"""원티드(wanted.co.kr) 어댑터.

중요: 원티드는 SPA라 DOM 구조가 자주 바뀌고, 클래스명이 난독화되어 있습니다.
APPLY_BUTTON_SELECTORS/SUBMIT_BUTTON_SELECTORS는 "이 정도 구조일 것"이라는
합리적인 추정치로 시작점을 잡아둔 것이고, 실제로 쓰기 전에 반드시 본인
계정으로 한 번 dry_run으로 돌려보면서 맞는지 확인해야 합니다. 셀렉터가
깨졌다면:

    playwright codegen https://www.wanted.co.kr

로 직접 클릭해보면서 실제 셀렉터를 뽑아 아래 상수들을 교체하세요.

LOGIN_URL은 실제 브라우저로 직접 확인했습니다 (2026-08-17) - `www.wanted.co.kr
/login`은 404였고(예전 값, 버그였음), 실제 로그인은 `www.wanted.co.kr`의
"회원가입/로그인" 버튼을 눌러야 별도 도메인 `id.wanted.co.kr/login`(Wanted
OneID, 카카오/애플/구글/이메일 로그인)으로 이동합니다. 쿼리스트링
(`service`, `before_url`, `client_id` 등)은 매번 동적으로 붙지만 쿼리 없이
`https://id.wanted.co.kr/login`만 열어도 같은 로그인 폼이 뜨는 것까지
확인했습니다.

이 어댑터는 '내 계정으로 로그인해서 저장해둔 세션'을 재사용하는 것 외에
어떤 형태의 봇 탐지 우회(스텔스 플러그인, 지문 위장 등)도 시도하지 않습니다.
그런 기법은 플랫폼의 어뷰징 방지 장치를 의도적으로 무력화하는 것이라
이 프로젝트 범위에 넣지 않기로 했습니다 - 필요하다고 판단되면 본인 책임 하에
직접 추가하세요.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError

from . import generic_filler
from .base import PlatformAdapter, register

LOGIN_URL = "https://id.wanted.co.kr/login"

# TODO: 실제 DOM 확인 후 필요하면 교체 (playwright codegen으로 확인 권장)
APPLY_BUTTON_SELECTORS = [
    "button:has-text('지원하기')",
    "a:has-text('지원하기')",
]
SUBMIT_BUTTON_SELECTORS = [
    "button:has-text('제출하기')",
    "button:has-text('지원 완료')",
]
RESUME_UPLOAD_SELECTOR = "input[type=file]"


@register
class WantedAdapter(PlatformAdapter):
    name = "wanted"

    def login_url(self) -> str:
        return LOGIN_URL

    def _click_first_match(self, page: Page, selectors: list[str], timeout_ms: int = 5000) -> bool:
        for sel in selectors:
            try:
                loc = page.locator(sel).first
                loc.wait_for(state="visible", timeout=timeout_ms)
                loc.click()
                return True
            except PlaywrightTimeoutError:
                continue
        return False

    def fill_and_submit(
        self,
        page: Page,
        queue_item: dict,
        resume_file_path: Optional[str],
        dry_run: bool,
    ) -> dict:
        apply_url = queue_item.get("apply_url")
        if not apply_url:
            return {"success": False, "message": "apply_url이 없어서 어디로 가야 할지 모릅니다.", "screenshot_path": None}

        page.goto(apply_url, wait_until="domcontentloaded")

        clicked = self._click_first_match(page, APPLY_BUTTON_SELECTORS)
        if not clicked:
            shot = self._save_screenshot(page, queue_item["id"], "no_apply_button")
            return {
                "success": False,
                "message": "지원하기 버튼을 못 찾았습니다. 셀렉터를 확인해주세요 (wanted.py APPLY_BUTTON_SELECTORS).",
                "screenshot_path": shot,
            }

        values = {
            "cover_letter": queue_item.get("draft_cover_letter", ""),
            "resume_summary": queue_item.get("draft_resume_summary", ""),
        }
        report = generic_filler.fill_form(page, values)

        if resume_file_path and Path(resume_file_path).exists():
            try:
                page.locator(RESUME_UPLOAD_SELECTOR).first.set_input_files(resume_file_path)
            except Exception:
                pass  # 업로드 필드가 없는 폼일 수도 있음

        if report.unmatched_labels:
            # 자기소개서 문항이 회사마다 달라서 자동 매칭이 안 되는 케이스가 흔합니다.
            # 이런 경우는 제출을 강행하지 않고 사람에게 넘깁니다.
            shot = self._save_screenshot(page, queue_item["id"], "unmatched_fields")
            return {
                "success": False,
                "message": (
                    "자동으로 못 채운 필드가 있습니다 (아마 회사별 커스텀 질문): "
                    f"{report.unmatched_labels}. 수동으로 마무리해주세요."
                ),
                "screenshot_path": shot,
            }

        if dry_run:
            shot = self._save_screenshot(page, queue_item["id"], "dry_run_before_submit")
            return {
                "success": True,
                "message": "DRY RUN: 폼은 다 채웠지만 제출 버튼은 누르지 않았습니다.",
                "screenshot_path": shot,
            }

        submitted = self._click_first_match(page, SUBMIT_BUTTON_SELECTORS)
        shot = self._save_screenshot(page, queue_item["id"], "after_submit" if submitted else "submit_failed")
        if not submitted:
            return {
                "success": False,
                "message": "제출 버튼을 못 찾았습니다. 셀렉터를 확인해주세요 (SUBMIT_BUTTON_SELECTORS).",
                "screenshot_path": shot,
            }

        return {"success": True, "message": "제출 완료.", "screenshot_path": shot}

    def _save_screenshot(self, page: Page, item_id: str, tag: str) -> str:
        path = self.screenshot_dir / f"{item_id}_{tag}.png"
        try:
            page.screenshot(path=str(path))
        except Exception:
            return ""
        return str(path)
