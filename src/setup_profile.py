"""마스터 프로필을 대화형으로 만드는 CLI.

터미널에서 질문에 답하면, 답변을 모아서 Claude에게 "정리만" 시킵니다
(없는 내용을 지어내지 말고 사용자가 말한 것만 문서 형식으로 정돈하라고
명시적으로 지시함). 결과는 profile/master_profile.md 에 저장되고,
다시 실행하면 기존 내용을 보여주고 이어서/수정해서 채울 수 있습니다.
"""

from __future__ import annotations

import os
from pathlib import Path

import anthropic

PROFILE_PATH = Path(os.environ.get("PROFILE_PATH", "./profile/master_profile.md"))
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

QUESTIONS = [
    ("basic_info", "이름, 이메일, 전화번호, 포트폴리오/깃허브/링크드인 링크를 알려주세요."),
    ("pitch", "본인을 한두 문장으로 소개한다면? (예: N년차 OO 개발자, 어떤 강점이 있는지)"),
    (
        "career",
        "경력을 회사별로 알려주세요. 회사명/기간/직무/주요 성과(가능하면 숫자로)/사용 기술을 "
        "포함해서, 여러 회사가 있으면 줄바꿈으로 구분해서 편하게 적어주세요.",
    ),
    (
        "projects",
        "따로 강조하고 싶은 프로젝트가 있나요? 프로젝트명/기간/역할/문제와 한 일/결과를 적어주세요.",
    ),
    ("skills", "보유 스킬을 적어주세요 (언어, 프레임워크/툴, 기타)."),
    ("education", "학력이나 자격증이 있다면 적어주세요. 없으면 그냥 엔터."),
    (
        "preferences",
        "희망 직무, 희망 연봉대(선택), 희망 근무형태, 이직 사유나 다음 커리어에서 원하는 것을 "
        "적어주세요.",
    ),
]

ORGANIZE_SYSTEM_PROMPT = """\
당신은 사용자가 방금 답한 내용을 아래 마크다운 템플릿 형식으로 '정리'하는 역할입니다.
반드시 지킬 것:
1. 사용자가 말하지 않은 사실을 추가하거나 지어내지 마세요. 표현만 다듬으세요.
2. 정보가 없는 항목은 비워두거나 "(미기재)"로 남겨두세요.
3. 아래 템플릿의 섹션 구조를 그대로 따르세요.

템플릿:
# 마스터 프로필

## 기본 정보
- 이름:
- 이메일:
- 전화번호:
- 포트폴리오/깃허브/링크드인:

## 한 줄 소개 (엘리베이터 피치)

## 경력
### [회사명] ([기간])
- 직무:
- 주요 성과:
- 사용 기술/스택:

## 프로젝트
### [프로젝트명]
- 기간:
- 역할:
- 문제/배경:
- 한 일:
- 결과:

## 스킬
- 언어:
- 프레임워크/툴:
- 기타:

## 학력/자격증

## 희망 조건
- 희망 직무/포지션:
- 희망 연봉 범위 (선택):
- 희망 근무 형태:
- 이직 사유 / 다음 커리어에서 원하는 것:

## 지원 시 주의사항 (Writer Agent가 반드시 지켜야 할 것)
- 과장하거나 없는 경험을 지어내지 말 것
- 실제 마스터 프로필에 없는 내용은 JD에 맞춰 "강조"만 하고 "창작"하지 말 것
"""


def _ask(prompt: str) -> str:
    print(f"\n{prompt}")
    print("(여러 줄 입력 가능, 다 쓰고 빈 줄에서 Enter 두 번으로 종료)")
    lines = []
    while True:
        line = input("> ")
        if line == "" and (not lines or lines[-1] == ""):
            break
        lines.append(line)
    return "\n".join(lines).strip()


def run_interview() -> None:
    if PROFILE_PATH.exists() and PROFILE_PATH.stat().st_size > 0:
        print(f"기존 프로필이 있습니다: {PROFILE_PATH}")
        print("이번 인터뷰 답변으로 덮어씁니다. 기존 파일은 별도로 백업해두세요 (cp 명령 등).")

    answers = {}
    for key, question in QUESTIONS:
        answers[key] = _ask(question)

    raw_answers_text = "\n\n".join(f"[{key}]\n{value}" for key, value in answers.items())

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=4096,
        system=ORGANIZE_SYSTEM_PROMPT,
        messages=[{"role": "user", "content": f"다음은 사용자 답변입니다:\n\n{raw_answers_text}"}],
    )
    markdown = "".join(block.text for block in response.content if block.type == "text")

    PROFILE_PATH.parent.mkdir(parents=True, exist_ok=True)
    PROFILE_PATH.write_text(markdown, encoding="utf-8")
    print(f"\n저장 완료: {PROFILE_PATH}")
    print("내용을 한 번 직접 열어서 확인/수정하는 걸 추천합니다 (특히 숫자로 된 성과들).")


if __name__ == "__main__":
    run_interview()
