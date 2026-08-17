"""이력 원장(career ledger) 구조화 스키마.

기존 Profile.markdown_text(자유 텍스트 한 덩어리)를 대체한다. 이 파일은
anthropic을 import하지 않는 순수 Pydantic + stdlib 모듈이라 어디서든
(DB 계층, 채팅 툴, API 스키마, writer 파이프라인) 의존성 걱정 없이 가져다
쓸 수 있다.

LEDGER_TOOL은 인터뷰 답변/자유 텍스트를 구조화된 CareerLedger로 만들 때
공통으로 쓰는 tool-use 스키마다 (src/setup_profile.py의 부트스트랩,
src/chat/profile_interview.py의 수시 병합 둘 다 이 하나의 스키마를 공유).
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


def _short_id() -> str:
    return uuid.uuid4().hex[:8]


class Contact(BaseModel):
    name: str = ""
    email: str = ""
    phone: str = ""
    links: list[str] = Field(default_factory=list)  # 포트폴리오/깃허브/링크드인


class WorkExperience(BaseModel):
    id: str = Field(default_factory=_short_id)
    company: str
    title: str = ""
    period: str = ""  # 자유 텍스트: "2021.03 ~ 2023.05" / "2021.03 ~ 재직중"
    is_current: bool = False  # 지금 재직 중인 회사인지 - period 자유 텍스트 파싱에 기대지 않기 위한 명시적 플래그
    achievements: list[str] = Field(default_factory=list)
    tech_stack: list[str] = Field(default_factory=list)


class Project(BaseModel):
    id: str = Field(default_factory=_short_id)
    name: str
    period: str = ""
    role: str = ""
    problem: str = ""
    actions: str = ""
    result: str = ""


class Education(BaseModel):
    id: str = Field(default_factory=_short_id)
    school: str
    degree: str = ""
    field: str = ""
    period: str = ""
    note: str = ""  # 자격증 등 자유 텍스트


class Skills(BaseModel):
    languages: list[str] = Field(default_factory=list)
    frameworks_tools: list[str] = Field(default_factory=list)
    other: list[str] = Field(default_factory=list)


class Preferences(BaseModel):
    desired_roles: list[str] = Field(default_factory=list)
    salary_range: str = ""
    work_style: str = ""
    motivation: str = ""


class CareerLedger(BaseModel):
    contact: Contact = Field(default_factory=Contact)
    pitch: str = ""
    work_experiences: list[WorkExperience] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    skills: Skills = Field(default_factory=Skills)
    education: list[Education] = Field(default_factory=list)
    preferences: Preferences = Field(default_factory=Preferences)


LEDGER_TOOL_NAME = "submit_career_ledger"

LEDGER_TOOL = {
    "name": LEDGER_TOOL_NAME,
    "description": "사용자의 커리어 정보를 구조화된 career ledger로 제출합니다.",
    "input_schema": {k: v for k, v in CareerLedger.model_json_schema().items() if k != "title"},
}


def is_ledger_effectively_empty(ledger: CareerLedger) -> bool:
    """프로필이 실질적으로 비어있는지 - writer.py에 넘기기에 충분한 최소 조건.

    예전의 ">200자" 가드를 대체한다. 렌더링이 결정론적 템플릿이라
    헤더/라벨만으로도 200자를 쉽게 넘기 때문에 글자수 기준은 더 이상
    의미가 없다 - 대신 "매칭에 쓸 실체가 하나라도 있는가"를 구조적으로 본다.
    """
    return not ledger.pitch.strip() and not ledger.work_experiences and not ledger.projects


def find_ledger_gaps(ledger: CareerLedger) -> list[str]:
    """원장에서 부족한 부분을 휴리스틱으로 찾는다.

    채팅 툴 profile_status와 프론트엔드 원장 뷰어 둘 다 이 함수를 재사용한다.
    """
    gaps: list[str] = []
    if not ledger.pitch.strip():
        gaps.append("한 줄 소개(엘리베이터 피치)가 없습니다.")
    if not ledger.work_experiences and not ledger.projects:
        gaps.append("경력이나 프로젝트 정보가 하나도 없습니다.")
    elif ledger.work_experiences and not any(exp.is_current for exp in ledger.work_experiences):
        gaps.append(
            "현재 재직 중인 회사가 표시되어 있지 않습니다 - 지금 다니는 곳이 있다면 알려주세요 "
            "(연봉협상 자료나 이력서를 정확히 만들려면 필요합니다)."
        )
    for exp in ledger.work_experiences:
        if not exp.achievements:
            gaps.append(f"'{exp.company}' 경력에 주요 성과가 없습니다.")
        elif not any(any(ch.isdigit() for ch in a) for a in exp.achievements):
            gaps.append(f"'{exp.company}' 경력의 성과가 정량화(숫자)되어 있지 않습니다.")
    for p in ledger.projects:
        if not p.result.strip():
            gaps.append(f"'{p.name}' 프로젝트에 결과가 기재되어 있지 않습니다.")
    if not ledger.skills.languages and not ledger.skills.frameworks_tools:
        gaps.append("스킬(언어/프레임워크) 정보가 부족합니다.")
    return gaps


def render_ledger_as_text(ledger: CareerLedger) -> str:
    """CareerLedger를 Writer Agent/사람이 읽을 마크다운 텍스트로 직렬화.

    순수 함수 - LLM 호출 없음. 예전 master_profile.md 템플릿과 같은 섹션
    구조를 따른다."""
    lines: list[str] = ["# 마스터 프로필", ""]
    c = ledger.contact
    lines += [
        "## 기본 정보",
        f"- 이름: {c.name or '(미기재)'}",
        f"- 이메일: {c.email or '(미기재)'}",
        f"- 전화번호: {c.phone or '(미기재)'}",
        f"- 포트폴리오/깃허브/링크드인: {', '.join(c.links) if c.links else '(미기재)'}",
        "",
        "## 한 줄 소개 (엘리베이터 피치)",
        ledger.pitch or "(미기재)",
        "",
        "## 경력",
    ]
    if not ledger.work_experiences:
        lines.append("(미기재)")
    for exp in ledger.work_experiences:
        current_tag = " (현재 재직 중)" if exp.is_current else ""
        lines.append(f"### {exp.company} ({exp.period or '기간 미기재'}){current_tag}")
        lines.append(f"- 직무: {exp.title or '(미기재)'}")
        lines.append("- 주요 성과:" if exp.achievements else "- 주요 성과: (미기재)")
        lines += [f"  - {a}" for a in exp.achievements]
        lines.append(f"- 사용 기술/스택: {', '.join(exp.tech_stack) if exp.tech_stack else '(미기재)'}")
    lines += ["", "## 프로젝트"]
    if not ledger.projects:
        lines.append("(미기재)")
    for p in ledger.projects:
        lines.append(f"### {p.name} ({p.period or '기간 미기재'})")
        lines.append(f"- 역할: {p.role or '(미기재)'}")
        lines.append(f"- 문제/배경: {p.problem or '(미기재)'}")
        lines.append(f"- 한 일: {p.actions or '(미기재)'}")
        lines.append(f"- 결과: {p.result or '(미기재)'}")
    s = ledger.skills
    lines += [
        "",
        "## 스킬",
        f"- 언어: {', '.join(s.languages) if s.languages else '(미기재)'}",
        f"- 프레임워크/툴: {', '.join(s.frameworks_tools) if s.frameworks_tools else '(미기재)'}",
        f"- 기타: {', '.join(s.other) if s.other else '(미기재)'}",
        "",
        "## 학력/자격증",
    ]
    if not ledger.education:
        lines.append("(미기재)")
    for e in ledger.education:
        detail = " ".join(x for x in [e.degree, e.field] if x)
        line = f"- {e.school}{(' - ' + detail) if detail else ''} ({e.period or '기간 미기재'})"
        if e.note:
            line += f" {e.note}"
        lines.append(line)
    pr = ledger.preferences
    lines += [
        "",
        "## 희망 조건",
        f"- 희망 직무/포지션: {', '.join(pr.desired_roles) if pr.desired_roles else '(미기재)'}",
        f"- 희망 연봉 범위: {pr.salary_range or '(미기재)'}",
        f"- 희망 근무 형태: {pr.work_style or '(미기재)'}",
        f"- 이직 사유 / 다음 커리어에서 원하는 것: {pr.motivation or '(미기재)'}",
        "",
        "## 지원 시 주의사항 (Writer Agent가 반드시 지켜야 할 것)",
        "- 과장하거나 없는 경험을 지어내지 말 것",
        '- 실제 마스터 프로필에 없는 내용은 JD에 맞춰 "강조"만 하고 "창작"하지 말 것',
    ]
    return "\n".join(lines)
