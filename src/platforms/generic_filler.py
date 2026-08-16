"""라벨 텍스트를 보고 어떤 필드에 뭘 채울지 추측하는 범용 폼 필러.

제미나이가 제안했던 방식과 동일합니다: 페이지의 input/textarea를 훑어서
각각의 라벨(주변 텍스트, placeholder, aria-label 등)을 뽑고, 키워드
매칭으로 queue_item의 어떤 값을 넣을지 결정합니다.

이 방식은 플랫폼마다 DOM이 달라도 어느 정도 재사용 가능하다는 장점이 있지만,
자기소개서처럼 자유 서술형 질문(예: "지원 동기를 서술하시오", "협업 경험을
설명하시오")은 회사마다 문항이 다 달라서 단순 키워드 매칭으로는 못 채웁니다.
그런 문항은 UNMATCHED로 리스트업해서 사람이 보게 하고, 필요하면
`extra_answers`에 문항별 답을 미리 넣어줄 수 있게 열어뒀습니다.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from playwright.sync_api import Locator, Page

# (키워드들, queue_item에서 가져올 필드 이름)
FIELD_KEYWORDS: list[tuple[list[str], str]] = [
    (["이름", "성명", "성함", "name"], "applicant_name"),
    (["이메일", "email", "e-mail"], "applicant_email"),
    (["전화", "휴대폰", "연락처", "phone"], "applicant_phone"),
    (["자기소개", "지원동기", "지원 동기", "cover letter", "자소서"], "cover_letter"),
    (["경력요약", "경력 요약", "경력기술", "career summary", "resume summary"], "resume_summary"),
]


@dataclass
class FieldMatch:
    label: str
    matched_key: str | None
    locator: Locator
    filled: bool = False


@dataclass
class FillReport:
    matched: list[FieldMatch] = field(default_factory=list)
    unmatched_labels: list[str] = field(default_factory=list)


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


def fill_form(page: Page, values: dict[str, str]) -> FillReport:
    """values 예: {"applicant_name": "홍길동", "cover_letter": "...", ...}"""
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
        else:
            report.unmatched_labels.append(label or "(라벨 없음)")

        report.matched.append(match)

    return report
