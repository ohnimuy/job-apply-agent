"""플랫폼 어댑터 공통 인터페이스.

새 플랫폼(사람인, 잡코리아, 링크드인 등)을 추가하고 싶으면 이 클래스를
상속해서 platforms/ 아래 파일 하나만 더 만들면 됩니다. Executor Agent는
platform 문자열을 보고 여기 registry에서 알맞은 어댑터를 골라 씁니다.
"""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from playwright.sync_api import Page

_DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))


class PlatformAdapter(ABC):
    name: str = "base"

    def __init__(
        self,
        user_id: str,
        storage_state_dir: Optional[str] = None,
        screenshot_dir: Optional[str] = None,
    ) -> None:
        self.user_id = user_id
        self.storage_state_dir = Path(storage_state_dir or _DATA_DIR / "sessions") / user_id
        self.storage_state_dir.mkdir(parents=True, exist_ok=True)
        self._screenshot_dir = Path(screenshot_dir or _DATA_DIR / "screenshots") / user_id
        self._screenshot_dir.mkdir(parents=True, exist_ok=True)

    @property
    def storage_state_path(self) -> Path:
        return self.storage_state_dir / f"{self.name}.json"

    @property
    def screenshot_dir(self) -> Path:
        return self._screenshot_dir

    def has_saved_session(self) -> bool:
        return self.storage_state_path.exists()

    @abstractmethod
    def login_url(self) -> str:
        """사용자가 수동으로 로그인할 페이지 URL. `cli.py login` 커맨드에서 씁니다."""

    @abstractmethod
    def fill_and_submit(
        self,
        page: Page,
        queue_item: dict,
        resume_file_path: Optional[str],
        dry_run: bool,
    ) -> dict:
        """폼을 채우고 (dry_run이 아니면) 제출까지 수행.

        반환값: {"success": bool, "message": str, "screenshot_path": Optional[str]}
        dry_run=True 일 때는 실제 제출 버튼을 누르지 않고, 뭘 했을지만 기록합니다.
        """


_REGISTRY: dict[str, type[PlatformAdapter]] = {}


def register(adapter_cls: type[PlatformAdapter]) -> type[PlatformAdapter]:
    _REGISTRY[adapter_cls.name] = adapter_cls
    return adapter_cls


def get_adapter(platform: str, user_id: str) -> PlatformAdapter:
    if platform not in _REGISTRY:
        raise ValueError(
            f"'{platform}' 플랫폼 어댑터가 없습니다. 지원 목록: {list(_REGISTRY.keys())}. "
            "platforms/ 아래에 새 어댑터를 추가하고 등록해주세요."
        )
    return _REGISTRY[platform](user_id=user_id)


def list_registered_platforms() -> list[str]:
    return list(_REGISTRY.keys())
