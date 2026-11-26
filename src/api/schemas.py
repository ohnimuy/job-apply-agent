"""Pydantic 요청/응답 모델.

requirements.txt에는 있었지만 실제로는 안 쓰이던 pydantic이 여기서 처음
실사용된다 - FastAPI 라우트의 입출력 검증/문서화용."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel

from ..profile_schema import CareerLedger


class LoginRequest(BaseModel):
    email: str
    password: str


class RegisterRequest(BaseModel):
    email: str
    password: str
    name: Optional[str] = None


class UserOut(BaseModel):
    id: str
    email: str


class AddJDRequest(BaseModel):
    url: Optional[str] = None
    raw_text: Optional[str] = None
    platform_hint: Optional[str] = None


class QueueItemOut(BaseModel):
    id: str
    user_id: str
    platform: str
    company: str
    job_title: str
    jd_text: str
    apply_url: Optional[str] = None
    fit_score: int
    reasoning: str
    matched_strengths: list[str]
    gaps: list[str]
    draft_resume_summary: str
    draft_cover_letter: str
    highlighted_projects: list[str]
    status: str
    created_at: str
    submitted_at: Optional[str] = None
    error: Optional[str] = None


class ApproveBatchRequest(BaseModel):
    ids: Optional[list[str]] = None  # None이면 drafted 전부 승인


class ApproveBatchResponse(BaseModel):
    approved: list[str]


class ExecutorRunRequest(BaseModel):
    platforms: Optional[list[str]] = None
    resume_file_path: Optional[str] = None
    dry_run: bool = True  # CLAUDE.md 4대 원칙: dry_run 기본값은 항상 True
    headless: bool = True


class ExecutorRunResponse(BaseModel):
    results: list[dict]


class ProfileOut(BaseModel):
    ledger: CareerLedger
    rendered_text: str
    gaps: list[str]


class ProfileUpdateRequest(BaseModel):
    ledger: CareerLedger


class PlatformStatusOut(BaseModel):
    platform: str
    logged_in: bool


class PlatformLoginStartResponse(BaseModel):
    token: str
    login_url: str


class ConfirmLoginRequest(BaseModel):
    token: str


class ConfirmLoginResponse(BaseModel):
    storage_state_path: str
