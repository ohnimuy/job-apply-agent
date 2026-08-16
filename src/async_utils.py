"""asyncio 유틸.

Playwright의 sync API는 "현재 스레드에 이미 실행 중인 이벤트 루프가 있으면"
에러를 던진다 (`Sync API inside the asyncio loop`). `asyncio.to_thread()`의
기본 동작은 공유 스레드풀(ThreadPoolExecutor)에서 스레드를 재사용하는데,
아직 stop()되지 않은 Playwright 인스턴스(예: 로그인 확인을 아직 안 받은
`start_login()`)가 내부적으로 자신이 실행된 스레드에 이벤트 루프를 붙여둔
채로 남아있는 상태에서, 그 스레드가 재사용되어 다른 Playwright 호출이
겹치면 "이미 루프가 있다"고 오탐하며 깨진다 - 실제로 겪은 버그다
(`start_login("wanted")`가 confirm되지 않은 채 열려있는 동안, 채팅에서 다시
`start_login`을 호출했더니 이 에러로 크래시함).

`run_in_fresh_thread()`은 매번 완전히 새로운 `threading.Thread`를 만들어서
공유 풀을 아예 쓰지 않는다 - Playwright를 건드리는 모든 async 디스패치
지점(`src/graphs/executor_graph.py`, `src/api/routers/platforms.py`,
`src/chat/tools.py`)에서 `asyncio.to_thread()` 대신 이걸 써야 한다.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Callable, TypeVar

T = TypeVar("T")


async def run_in_fresh_thread(func: Callable[..., T], *args, **kwargs) -> T:
    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()

    def runner() -> None:
        try:
            result = func(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 - 호출자에게 그대로 전달
            loop.call_soon_threadsafe(future.set_exception, exc)
        else:
            loop.call_soon_threadsafe(future.set_result, result)

    threading.Thread(target=runner, daemon=True).start()
    return await future
