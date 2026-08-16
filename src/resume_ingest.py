"""이력서(파일/URL)를 텍스트로 바꾸는 유틸리티.

src/jd_ingest.py와 같은 역할 - "그 문서 하나"를 텍스트로 바꾸는 것까지만
하고, 그 뒤의 "원장에 반영"은 src/chat/profile_interview.py의
merge_freeform()이 이미 하는 일을 그대로 재사용한다 (새 병합 로직을 또
만들지 않음).

fetch_resume_text_from_url()은 Playwright 브라우저 자동화가 아니라
jd_ingest.fetch_jd_text_from_url()과 같은 선상의 "사용자가 준 URL 하나를
가져오는" 가벼운 requests 요청이다 - CLAUDE.md 원칙 2(자동 크롤링 금지/
브라우저 액션 경계)는 Playwright로 플랫폼을 탐색/검색하는 것을 대상으로
하는 원칙이라, 이 함수는 그 적용 대상이 아니다.

알려진 한계: PDF/DOCX 판별은 URL 확장자만 본다 (Content-Type 스니핑 안 함) -
확장자 없는 다운로드 링크는 HTML로 취급되어 실패할 수 있다. 스캔 이미지
PDF(텍스트 레이어 없음)는 빈 문자열이 추출된다 - OCR은 범위 밖.
"""

from __future__ import annotations

import io
from pathlib import Path

import requests
from docx import Document
from pypdf import PdfReader

from .jd_ingest import USER_AGENT, fetch_jd_text_from_url


def extract_text_from_pdf_bytes(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def extract_text_from_docx_bytes(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text)
    return "\n".join(parts)


def extract_resume_text_from_file(file_path: str) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()
    data = path.read_bytes()
    if suffix == ".pdf":
        return extract_text_from_pdf_bytes(data)
    if suffix == ".docx":
        return extract_text_from_docx_bytes(data)
    if suffix in (".txt", ".md"):
        return data.decode("utf-8", errors="ignore")
    raise ValueError(f"지원하지 않는 파일 형식입니다: {suffix or '(확장자 없음)'} (pdf/docx/txt만 가능)")


def fetch_resume_text_from_url(url: str, timeout: int = 15) -> str:
    lowered = url.lower()
    if lowered.endswith(".pdf"):
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        return extract_text_from_pdf_bytes(resp.content)
    if lowered.endswith(".docx"):
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
        return extract_text_from_docx_bytes(resp.content)
    return fetch_jd_text_from_url(url, timeout=timeout)
