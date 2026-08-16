"""JD 입력을 정규화된 텍스트로 바꾸는 유틸리티.

사용자가 URL / 붙여넣은 텍스트 / 캡처 이미지 중 아무거나 줄 수 있다고
했으므로 세 경로를 다 지원합니다. 여기서는 "그 JD 페이지 하나"만 가져오는
것이지, 플랫폼을 돌아다니며 목록을 긁는 크롤러가 아닙니다 (Scraper Agent는
쓰지 않기로 했음 - 사용자가 발견한 공고를 그때그때 넣어주는 방식).
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Optional

import requests
from bs4 import BeautifulSoup

from .state import JDInput

USER_AGENT = (
    "Mozilla/5.0 (compatible; job-apply-agent/0.1; personal use JD fetch)"
)


def fetch_jd_text_from_url(url: str, timeout: int = 15) -> str:
    """공고 URL 하나를 가져와 본문 텍스트만 대충 추출.

    주의: 이건 '내 계정으로 로그인해서 보는 한 페이지'를 가져오는 정도의
    가벼운 요청입니다. 대량으로 여러 페이지를 순회하거나, 로그인 세션을
    위장해서 우회하는 용도로 이 함수를 확장하지 마세요 - 그런 크롤링은
    플랫폼 이용약관과 충돌할 가능성이 높습니다.
    """
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines)


def image_to_base64(image_path: str) -> tuple[str, str]:
    """이미지 파일을 (base64 데이터, media_type)으로 변환. Claude vision에 바로 넣기 위함."""
    path = Path(image_path)
    ext = path.suffix.lower().lstrip(".")
    media_type = {
        "png": "image/png",
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "webp": "image/webp",
    }.get(ext, "image/png")
    data = base64.standard_b64encode(path.read_bytes()).decode("utf-8")
    return data, media_type


def normalize_jd_input(jd_input: JDInput) -> tuple[Optional[str], Optional[dict]]:
    """jd_input을 (jd_text, image_block) 튜플로 정규화.

    - raw_text가 있으면 그대로 사용
    - url이 있으면 페이지에서 텍스트 추출
    - image_path가 있으면 텍스트는 None으로 두고, Claude에 바로 넘길 수 있는
      image content block을 만들어서 반환 (Writer Agent가 vision으로 직접 읽음)
    """
    if jd_input.get("raw_text"):
        return jd_input["raw_text"], None

    if jd_input.get("url"):
        return fetch_jd_text_from_url(jd_input["url"]), None

    if jd_input.get("image_path"):
        data, media_type = image_to_base64(jd_input["image_path"])
        image_block = {
            "type": "image",
            "source": {"type": "base64", "media_type": media_type, "data": data},
        }
        return None, image_block

    raise ValueError("jd_input에 url / raw_text / image_path 중 하나는 있어야 합니다.")
