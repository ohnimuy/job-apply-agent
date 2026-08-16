"""SQLite 엔진/세션 팩토리.

LangGraph 노드(sync, Playwright 포함)와 FastAPI 라우트(async)가 같은 ./data/app.db
파일 하나를 쓴다. WAL + busy_timeout으로 동시 쓰기를 보호하는데, 이게 기존
src/queue_store.py의 threading.Lock을 대체하는 지점이다 - 여러 PlatformAgent가
동시에 쓰기를 시도해도 SQLite가 짧게 대기했다가 처리하지, "database is locked"로
바로 실패하지 않는다.
"""

from __future__ import annotations

import os
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

DATA_DIR = Path(os.environ.get("DATA_DIR", "./data"))
DB_PATH = DATA_DIR / "app.db"
DATABASE_URL = os.environ.get("DATABASE_URL", f"sqlite:///{DB_PATH}")
ASYNC_DATABASE_URL = DATABASE_URL.replace("sqlite:///", "sqlite+aiosqlite:///", 1)

_BUSY_TIMEOUT_MS = 5000


def _set_sqlite_pragma(dbapi_connection, connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
    cursor.close()


DATA_DIR.mkdir(parents=True, exist_ok=True)

engine = create_engine(DATABASE_URL, future=True)
event.listen(engine, "connect", _set_sqlite_pragma)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, class_=Session)

async_engine = create_async_engine(ASYNC_DATABASE_URL, future=True)
event.listen(async_engine.sync_engine, "connect", _set_sqlite_pragma)
AsyncSessionLocal = async_sessionmaker(bind=async_engine, expire_on_commit=False, class_=AsyncSession)
