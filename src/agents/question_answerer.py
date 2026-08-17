"""플랫폼 지원서 폼의 회사별 자유서술형 질문("지원 동기를 서술하시오" 등)에
대한 답변을 생성한다.

writer.py(src/agents/writer.py)가 만드는 resume_summary/cover_letter는 JD
전반에 대한 일반적인 초안이고, 실제 지원 폼에는 회사마다 다른 문항이 따로
있는 경우가 흔하다 (CLAUDE.md "알려진 한계"에 "회사별 커스텀 문항은 자동으로
못 채운다"로 남아있던 부분 - 실사용 중 "제출까진 자동화 안 해도 이력서/자소서
작성까지는 자동화되어야 한다"는 피드백을 받고 이 갭을 메웠다). 이 모듈은 그런
문항 하나하나에 대해, 이미 만들어진 초안 + 마스터 프로필만 근거로 짧은 답을
생성한다 - writer.py와 같은 "지어내지 않는다" 원칙을 공유한다.

Playwright 폼 채우기(src/platforms/*.py, generic_filler.py)는 완전히 sync
코드 경로다(sync Playwright API) - 여기서도 sync anthropic.Anthropic()을 쓴다.
writer.py와 같은 이유: 이 흐름 전체가 src/async_utils.py의
run_in_fresh_thread()로 이미 새 스레드에서 돌아가므로, sync 클라이언트를 써도
이벤트 루프를 막지 않는다."""

from __future__ import annotations

import os

import anthropic

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")

SYSTEM_PROMPT = """\
당신은 한 구직자를 대신해 채용 플랫폼 지원서 폼의 자유서술형 질문에 답하는 \
Agent입니다.

지켜야 할 원칙:
1. [마스터 프로필]과 [이미 작성된 이력서 요약/자기소개서]에 있는 사실만 근거로 \
   답하세요. 없는 경험이나 성과를 지어내지 마세요.
2. 질문에 정확히 맞는 답을 3~6문장 정도로 짧고 구체적으로 쓰세요. 여러 질문에 \
   복붙 가능한 뻔한 문구는 피하세요.
3. 확신이 서지 않는 부분은 과장하지 말고 정직하게 쓰세요 - 사람이 제출 전에 \
   반드시 검토합니다.
4. 답변 본문만 출력하세요. 설명, 인사말, 문항 재인용 등은 넣지 마세요.
"""


def answer_application_question(
    *, question: str, profile_text: str, jd_text: str, resume_summary: str, cover_letter: str
) -> str:
    """지원 폼의 자유서술형 문항 하나에 대한 답변을 생성한다.

    호출자(src/platforms/wanted.py 등)가 generic_filler.fill_form()의
    answer_question 콜백으로 이 함수를 partial 적용해서 넘긴다."""
    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=1024,
        system=SYSTEM_PROMPT,
        messages=[
            {
                "role": "user",
                "content": (
                    f"[채용공고]\n{jd_text}\n\n"
                    f"[마스터 프로필]\n{profile_text}\n\n"
                    f"[이미 작성된 이력서 요약]\n{resume_summary}\n\n"
                    f"[이미 작성된 자기소개서]\n{cover_letter}\n\n"
                    f"[지원서 폼의 질문]\n{question}\n\n"
                    "위 질문에 대한 답변만 작성하세요."
                ),
            }
        ],
    )
    return "".join(block.text for block in response.content if block.type == "text").strip()
