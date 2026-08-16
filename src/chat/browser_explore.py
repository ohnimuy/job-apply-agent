"""에이전트가 사용자 대신 브라우저로 탐색/검색하는 기능.

이번 서비스 재설계에서 CLAUDE.md의 "자동 크롤링(Scraper) 추가 금지" 원칙 범위를
사용자와 논의해서 좁혔다: 여러 플랫폼을 백그라운드에서 알아서 순회하는 자동
크롤러는 여전히 금지지만, **사용자가 채팅으로 그 턴에 명시적으로 요청했을
때만** 에이전트가 Playwright로 (본인 로그인 세션을 재사용해) 사람처럼 브라우저
액션을 수행해 탐색/검색하는 것은 허용한다. "한 번의 요청 = 한 번의 탐색
행동"이라는 경계는 유지된다 - 이 모듈은 스스로 반복 호출되거나 스케줄링되지
않는다 (그렇게 호출하지 않는 것은 src/chat/orchestrator.py의 시스템 프롬프트
책임).

search_jobs()의 검색 URL/셀렉터는 wanted.py의 기존 셀렉터들과 마찬가지로
실제 DOM을 검증하지 않은 추정치다 - 실제로 쓰기 전에 playwright codegen으로
직접 확인해야 한다.
"""

from __future__ import annotations

from playwright.sync_api import sync_playwright

from ..platforms.base import get_adapter


def search_jobs(user_id: str, platform: str, query: str) -> dict:
    """저장된 로그인 세션으로 해당 플랫폼을 검색해 후보 목록(원문 스니펫)을 돌려준다.

    호출자(오케스트레이터)는 이 함수를 사용자가 그 턴에 명시적으로 요청했을
    때만 호출해야 한다 - 여기서는 그 경계를 강제하지 않으므로 호출 시점 자체가
    중요하다."""
    adapter = get_adapter(platform, user_id=user_id)
    if not adapter.has_saved_session():
        return {
            "error": (
                f"{platform} 로그인 세션이 없습니다. 먼저 로그인해주세요 "
                "(start_login 툴 또는 웹 UI의 로그인 버튼)."
            )
        }

    # TODO: 플랫폼별 실제 검색 URL/셀렉터는 미검증 추정치. wanted.py처럼
    # playwright codegen으로 확인 후 교체할 것.
    search_urls = {
        "wanted": f"https://www.wanted.co.kr/search?query={query}",
    }
    search_url = search_urls.get(platform)
    if search_url is None:
        return {"error": f"{platform}은(는) 아직 search_jobs 검색 URL이 없습니다 (미구현)."}

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(storage_state=str(adapter.storage_state_path))
        page = context.new_page()
        page.goto(search_url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(1500)
        text = page.inner_text("body")
        browser.close()

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {"platform": platform, "query": query, "raw_text_snippet": "\n".join(lines[:200])}


def open_job_posting(user_id: str, url: str) -> dict:
    """공고 URL 하나를 실제 브라우저로 열어 본문 텍스트를 읽어온다.

    jd_ingest.fetch_jd_text_from_url(requests+BeautifulSoup)이 JS 렌더링이나
    로그인벽 때문에 실패하는 경우의 대체 경로. 로그인 세션은 재사용하지 않는다
    (공개된 JD 본문 열람이 목적이라 jd_ingest.fetch_jd_text_from_url과 같은
    선상의 가벼운 조회로 취급 - user_id는 호출 시그니처 일관성을 위해서만 받는다).
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=15000)
        page.wait_for_timeout(1000)
        text = page.inner_text("body")
        browser.close()

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return {"url": url, "jd_text": "\n".join(lines)}
