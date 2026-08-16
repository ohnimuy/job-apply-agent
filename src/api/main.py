"""FastAPI 앱 팩토리.

lifespan에서 DB 스키마 생성, 단일 유저 시딩, checkpointer를 프로세스 수명 동안
한 번만 열어서 컴파일된 ingest_graph와 함께 app.state에 보관한다 (요청마다
새로 열지 않음 - src/checkpointer.py 참고).
"""

from __future__ import annotations

# cli.py와 마찬가지로 .env를 가장 먼저 읽어야 한다 - 아래 내부 모듈들
# (checkpointer, db.bootstrap, agents.writer, api.security 등)이 전부
# 모듈 최상단에서 os.environ.get(...)으로 설정값을 읽으므로, load_dotenv()가
# 그 import들보다 먼저 실행되지 않으면 .env의 값이 반영되지 않는다.
from dotenv import load_dotenv

load_dotenv()

import os  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from ..checkpointer import open_checkpointer  # noqa: E402
from ..db import bootstrap  # noqa: E402
from ..graphs.ingest_graph import build_ingest_graph  # noqa: E402
from .routers import auth, chat, executor, platforms, profile, queue  # noqa: E402

FRONTEND_ORIGIN = os.environ.get("FRONTEND_ORIGIN", "http://localhost:5173")


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap.create_all()
    bootstrap.seed_user()

    async with open_checkpointer() as saver:
        app.state.ingest_graph = build_ingest_graph(saver)
        yield


def create_app() -> FastAPI:
    app = FastAPI(title="job-apply-agent", lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[FRONTEND_ORIGIN],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(auth.router)
    app.include_router(queue.router)
    app.include_router(platforms.router)
    app.include_router(executor.router)
    app.include_router(profile.router)
    app.include_router(chat.router)

    return app


app = create_app()
