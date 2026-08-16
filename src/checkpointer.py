"""LangGraph checkpointer 위치. src/graphs/ingest_graph.py의 승인 게이트
(interrupt())가 여기에 그래프 상태를 저장해서, 며칠 뒤에 승인/거절로 재개해도
Claude 호출이나 DB 삽입이 중복되지 않는다.

Stage 3의 FastAPI lifespan이 프로세스 시작 시 open_checkpointer()로 한 번 열어서
앱이 떠 있는 동안 계속 재사용한다 (요청마다 새로 열지 않음).
"""

from __future__ import annotations

import os
from pathlib import Path

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver

CHECKPOINTER_DB_PATH = os.environ.get("CHECKPOINTER_DB_PATH", "./data/checkpoints.sqlite")

Path(CHECKPOINTER_DB_PATH).parent.mkdir(parents=True, exist_ok=True)


def open_checkpointer():
    """`async with open_checkpointer() as saver:` 형태로 사용."""
    return AsyncSqliteSaver.from_conn_string(CHECKPOINTER_DB_PATH)
