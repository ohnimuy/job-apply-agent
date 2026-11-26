"""이력 원장(career ledger)을 대화형으로 만드는 CLI.

터미널에서 질문에 답하면, 답변을 모아서 Claude에게 구조화된 CareerLedger로
"정리만" 시킵니다 (없는 내용을 지어내지 말고 사용자가 말한 것만 스키마에
맞게 구조화하라고 명시적으로 지시함, tool_choice로 submit_career_ledger
호출을 강제). 결과는 src/db/profile_repo.py를 통해 유저별 DB 행으로
저장되고, 다시 실행하면 기존 내용을 덮어씁니다.

QUESTIONS/BOOTSTRAP_SYSTEM_PROMPT는 src/chat/profile_interview.py가 그대로
재사용한다 (채팅으로 한 턴씩 진행하는 버전) - 여기 있는 _ask()의 블로킹
input() 루프는 cli.py 전용으로만 남겨뒀다.

2026-08-17 이력 원장 재설계 전에는 답변을 자유 텍스트 마크다운으로만
정리했다(ORGANIZE_SYSTEM_PROMPT). 지금은 같은 "지어내지 말 것" 원칙을
유지한 채로 구조화된 CareerLedger를 만든다 - src/profile_schema.py 참고.
"""

from __future__ import annotations

import os

import anthropic

from .db import profile_repo
from .profile_schema import CareerLedger, LEDGER_TOOL, LEDGER_TOOL_NAME, is_ledger_effectively_empty

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

QUESTIONS = [
    ("basic_info", "이름, 이메일, 전화번호, 포트폴리오/깃허브/링크드인 링크를 알려주세요."),
    ("pitch", "본인을 한두 문장으로 소개한다면? (예: N년차 OO 개발자, 어떤 강점이 있는지)"),
    (
        "career",
        "경력을 회사별로 알려주세요. 회사명/기간/직무/주요 성과(가능하면 숫자로)/사용 기술을 "
        "포함해서, 여러 회사가 있으면 줄바꿈으로 구분해서 편하게 적어주세요. "
        "그리고 지금 재직 중인 곳이 있다면 어느 회사인지도 알려주세요 (없으면 없다고 해주세요).",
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

BOOTSTRAP_SYSTEM_PROMPT = """\
당신은 사용자가 방금 답한 인터뷰 내용을 구조화된 career ledger로 만드는
역할입니다. 반드시 submit_career_ledger 툴을 호출해서 결과를 제출하세요.

지켜야 할 원칙:
1. 사용자가 말하지 않은 사실을 추가하거나 지어내지 마세요. 답변에 있는
   내용을 스키마에 맞게 구조화하고 표현만 다듬으세요.
2. 회사/프로젝트/학력이 여러 개면 각각 별도 항목으로 나누세요.
3. 정보가 없는 필드는 빈 문자열이나 빈 배열로 남겨두세요 - 채우려고
   지어내지 마세요.
4. 성과(achievements)는 사용자가 말한 표현을 최대한 살리되, 여러 개면
   항목별로 나눠서 배열에 담으세요.
5. 경력이 여러 개면, 그중 지금도 재직 중인 회사가 있는지 확인해서 그
   항목의 is_current를 true로 표시하세요 - "재직중", "현재", "다니고 있다"
   같은 표현이나 종료 시점이 없는 기간(예: "2021.03 ~") 등을 근거로 판단하고,
   불확실하면 지어내지 말고 false로 두세요. 두 개 이상을 동시에 true로
   두지 마세요 (한 번에 한 회사만 재직 중일 수 있음).
6. 입력에 "[이미 알고 있는 정보]"가 있으면(예: 회원가입 시 미리 받아둔
   이름/이메일) 그 내용을 버리지 말고 최종 원장에 그대로 포함시키세요 -
   인터뷰 답변과 겹치는 필드(예: 이름을 다시 말한 경우)는 인터뷰 답변으로
   갱신해도 되지만, 인터뷰에서 언급 안 된 필드는 "이미 알고 있는 정보"
   그대로 유지하세요.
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


def run_interview(user_id: str) -> None:
    existing = profile_repo.get_ledger(user_id)
    if not is_ledger_effectively_empty(existing):
        print("기존 프로필이 있습니다. 이번 인터뷰 답변으로 덮어씁니다.")

    answers = {}
    for key, question in QUESTIONS:
        answers[key] = _ask(question)

    raw_answers_text = "\n\n".join(f"[{key}]\n{value}" for key, value in answers.items())

    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=8192,
        system=BOOTSTRAP_SYSTEM_PROMPT,
        tools=[LEDGER_TOOL],
        tool_choice={"type": "tool", "name": LEDGER_TOOL_NAME},
        messages=[{"role": "user", "content": f"다음은 사용자 답변입니다:\n\n{raw_answers_text}"}],
    )
    tool_use_block = next(b for b in response.content if b.type == "tool_use")
    ledger = CareerLedger.model_validate(tool_use_block.input)

    profile_repo.save_ledger(user_id, ledger)
    print("\n저장 완료.")
    print("내용을 한 번 직접 열어서 확인/수정하는 걸 추천합니다 (특히 숫자로 된 성과들).")
