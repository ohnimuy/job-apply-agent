"""PlatformAgent: 채용 플랫폼 하나를 전담하는 에이전트.

'병렬 에이전트로 설계해달라'는 요청에 대한 답이 이 파일입니다: 인스턴스
하나가 정확히 플랫폼 하나(원티드, 사람인, ...)만 담당합니다. 여러 개를
동시에 띄우면 (src/orchestrator.py 참고) 각자 자기 플랫폼의 로그인 세션과
큐 항목만 건드리면서 병렬로 지원 사이클을 돕니다. 플랫폼 간에 상태를
공유하지 않기 때문에 한 플랫폼(예: 사람인 - 아직 셀렉터 미구현)에서 에러가
나도 다른 플랫폼(원티드) 진행에는 영향이 없습니다.

이 클래스 자체는 상태를 갖지 않습니다 (stateless) - 실제 상태는 전부
DB(src/db/queue_repo.py, user_id + platform으로 필터링)에 있습니다. 그래서 매
사이클 새 인스턴스를 만들어도 문제없고, 여러 스레드에서 서로 다른 PlatformAgent
인스턴스를 동시에 굴려도 안전합니다 (SQLite WAL + busy_timeout이 동시 쓰기를
보호 - src/db/engine.py 참고).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..db import queue_repo
from ..platforms.base import get_adapter
from . import executor as executor_agent


@dataclass
class CycleResult:
    platform: str
    processed: int
    succeeded: int
    failed: int
    details: list[dict] = field(default_factory=list)


class PlatformAgent:
    def __init__(self, platform: str, user_id: str):
        self.platform = platform
        self.user_id = user_id
        # 등록 안 된 플랫폼 이름이면(오타 등) 여기서 바로 에러 -
        # 브라우저 띄우고 나서 실패하는 것보다 훨씬 빨리 알 수 있음.
        self.adapter = get_adapter(platform, user_id=user_id)

    def pending_count(self) -> int:
        """이번 사이클에서 처리할 approved 항목 수. 오케스트레이터가 이걸로
        '이 플랫폼 에이전트를 띄울 필요가 있는지'를 미리 판단합니다."""
        return len(queue_repo.list_items(self.user_id, status="approved", platform=self.platform))

    def run_cycle(
        self,
        resume_file_path: Optional[str] = None,
        dry_run: bool = True,
        headless: bool = True,
    ) -> CycleResult:
        """이 플랫폼의 '구직 사이클' 한 번.

        지금 설계에서는 자동 크롤링(Scraper)을 쓰지 않기로 했으므로, 사이클의
        실질적인 작업은 '승인된 항목 제출 실행'입니다 (초안 작성은 사용자가
        add-jd를 호출한 시점에 이미 끝나 있습니다). 나중에 이 플랫폼에 한해
        예: 지원 현황 확인, 읽음 확인 알림 처리 같은 단계를 추가하고 싶어지면
        이 메서드 안에 끼워 넣으면 됩니다 - 다른 플랫폼 에이전트에는 영향 없이
        그 플랫폼만 확장할 수 있습니다.
        """
        details = executor_agent.run_approved(
            user_id=self.user_id,
            platform=self.platform,
            resume_file_path=resume_file_path,
            dry_run=dry_run,
            headless=headless,
        )
        succeeded = sum(1 for d in details if d["success"])
        failed = sum(1 for d in details if not d["success"])
        return CycleResult(
            platform=self.platform,
            processed=len(details),
            succeeded=succeeded,
            failed=failed,
            details=details,
        )
