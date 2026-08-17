"""라벨 텍스트를 보고 어떤 필드에 뭘 채울지 추측하는 범용 폼 필러.

페이지의 input/textarea를 훑어서 각각의 라벨(주변 텍스트, placeholder,
aria-label 등)을 뽑고, 키워드 매칭으로 queue_item/원장의 어떤 값을 넣을지
결정한다. 이 방식은 플랫폼마다 DOM이 달라도 어느 정도 재사용 가능하다는
장점이 있다.

키워드 매칭으로 못 채우는 자유서술형 질문(예: "지원 동기를 서술하시오",
"협업 경험을 설명하시오")은 회사마다 문항이 다 달라서 고정된 키워드 테이블로는
매칭이 안 된다. 이런 필드는 `answer_question` 콜백(있으면)에 라벨 텍스트를
넘겨 답변을 받아 채운다 - 실제 사용처는
src/agents/question_answerer.answer_application_question()을 partial
적용한 함수(src/platforms/wanted.py 참고). 콜백이 없거나 textarea가 아닌
(select/checkbox 등 자유 서술이 아닌) 필드는 여전히 UNMATCHED로 리스트업해서
사람이 보게 한다 - 체크박스/드롭다운은 잘못 추측하면 되돌리기 번거로운
선택이라 자동 채움 대상에서 의도적으로 제외했다."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from playwright.sync_api import Locator, Page

# (키워드들, values 딕셔너리에서 가져올 키 이름)
FIELD_KEYWORDS: list[tuple[list[str], str]] = [
    (["이름", "성명", "성함", "name"], "applicant_name"),
    (["이메일", "email", "e-mail"], "applicant_email"),
    (["전화", "휴대폰", "연락처", "phone"], "applicant_phone"),
    (["포트폴리오", "깃허브", "github", "링크드인", "linkedin", "portfolio"], "portfolio_url"),
    (["기술스택", "보유기술", "사용기술", "스킬", "skill"], "skills"),
    (["자기소개", "지원동기", "지원 동기", "cover letter", "자소서"], "cover_letter"),
    (["경력요약", "경력 요약", "경력기술", "career summary", "resume summary"], "resume_summary"),
]


@dataclass
class FieldMatch:
    label: str
    matched_key: str | None
    locator: Locator
    filled: bool = False
    auto_answered: bool = False  # answer_question 콜백으로 채워졌으면 True


@dataclass
class FillReport:
    matched: list[FieldMatch] = field(default_factory=list)
    unmatched_labels: list[str] = field(default_factory=list)

    @property
    def auto_answered_labels(self) -> list[str]:
        return [m.label for m in self.matched if m.auto_answered]


def _label_for(page: Page, el: Locator) -> str:
    """input 하나에 대해 그럴듯한 라벨 텍스트를 최대한 긁어모음."""
    parts = []
    for attr in ("aria-label", "placeholder", "name", "id"):
        val = el.get_attribute(attr)
        if val:
            parts.append(val)
    try:
        el_id = el.get_attribute("id")
        if el_id:
            label_el = page.locator(f'label[for="{el_id}"]')
            if label_el.count() > 0:
                parts.append(label_el.first.inner_text())
    except Exception:
        pass
    return " ".join(parts)


def _is_freeform_question(el: Locator) -> bool:
    """자유서술형 문항일 가능성이 높은 요소인지 - textarea만 대상으로 한다.

    select/checkbox/radio 같은 선택형 입력은 잘못 추측하면 사람이 되돌리기
    번거로운 상태(예: 약관 동의 체크)를 만들 수 있어서 자동 답변 대상에서
    제외한다."""
    try:
        return el.evaluate("el => el.tagName.toLowerCase()") == "textarea"
    except Exception:
        return False


def fill_form(
    page: Page,
    values: dict[str, str],
    answer_question: Optional[Callable[[str], str]] = None,
) -> FillReport:
    """values 예: {"applicant_name": "홍길동", "cover_letter": "...", ...}

    answer_question이 주어지면, 키워드 매칭에 실패한 textarea에 한해 그 라벨을
    인자로 호출해서 받은 답을 채운다 (실패하거나 빈 문자열이면 UNMATCHED로
    남는다)."""
    report = FillReport()
    inputs = page.locator("input:not([type=hidden]), textarea").all()

    for el in inputs:
        try:
            if not el.is_visible():
                continue
        except Exception:
            continue

        label = _label_for(page, el)
        matched_key = None
        for keywords, key in FIELD_KEYWORDS:
            if any(kw.lower() in label.lower() for kw in keywords):
                matched_key = key
                break

        match = FieldMatch(label=label, matched_key=matched_key, locator=el)

        if matched_key and matched_key in values and values[matched_key]:
            try:
                el.fill(values[matched_key])
                match.filled = True
            except Exception:
                # contenteditable div 등 fill()이 안 먹는 경우는 어댑터 쪽에서
                # 플랫폼 전용 로직으로 처리하도록 남겨둠
                pass
        elif answer_question is not None and label and _is_freeform_question(el):
            try:
                answer = answer_question(label)
            except Exception:
                answer = ""
            if answer:
                try:
                    el.fill(answer)
                    match.filled = True
                    match.auto_answered = True
                except Exception:
                    pass

        if not match.filled:
            report.unmatched_labels.append(label or "(라벨 없음)")

        report.matched.append(match)

    return report
