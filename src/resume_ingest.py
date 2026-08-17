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
확장자 없는 다운로드 링크는 HTML로 취급되어 실패할 수 있다.

스캔 이미지 PDF(텍스트 레이어 없음)는 pypdf로는 빈 문자열만 나온다 - 이건
`extract_pdf_text_via_claude()`로 해결한다: Claude는 PDF를 네이티브
문서 타입으로 받아서 각 페이지를 필요하면 이미지로도 해석하기 때문에(내부적
으로 vision까지 쓰므로) pypdf보다 훨씬 강력하게 읽어낸다 - 실사용 중
"pypdf는 못 읽는데 클로드는 읽던데?"라는 정확한 지적을 받고 추가했다.
이 파일에서 유일하게 `anthropic`을 import하는 함수이고, 호출자(`routers/
chat.py`)가 pypdf 결과가 비어있을 때만 폴백으로 쓴다 - 매번 API를 호출하지
않는다.
"""

from __future__ import annotations

import base64
import io
import os
from pathlib import Path

import anthropic
import requests
from docx import Document
from pypdf import PdfReader

from .jd_ingest import USER_AGENT, fetch_jd_text_from_url

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-4-5")


def extract_text_from_pdf_bytes(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


async def extract_pdf_text_via_claude(data: bytes) -> str:
    """pypdf가 텍스트 레이어를 못 찾을 때(스캔 이미지 PDF 등) 쓰는 대체 경로.

    타임아웃을 명시적으로 준다 - 안 주면 SDK 기본값(수 분 단위)까지 그냥
    기다리게 되는데, 채팅 첨부는 사용자가 화면 앞에서 응답을 기다리는
    상황이라 그렇게 오래 걸리면 안 된다. 타임아웃이 나면 호출부
    (routers/chat.py)가 예외를 잡아서 "추출 실패" 안내 문구로 넘어간다."""
    b64 = base64.standard_b64encode(data).decode("utf-8")
    client = anthropic.AsyncAnthropic(timeout=30.0)
    response = await client.messages.create(
        model=MODEL,
        max_tokens=8192,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "document",
                        "source": {"type": "base64", "media_type": "application/pdf", "data": b64},
                    },
                    {
                        "type": "text",
                        "text": "이 문서에 있는 텍스트 내용을 그대로 옮겨 적어줘. 설명이나 요약 없이 원문 내용만.",
                    },
                ],
            }
        ],
    )
    return "".join(block.text for block in response.content if block.type == "text")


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
