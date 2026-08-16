"""세션 쿠키 서명/검증.

로컬호스트 전용 최소 인증이다 - 시딩된 유저 1명 + 서명 쿠키, OAuth/CSRF
토큰/레이트리밋 없음. 계획 문서 리스크 #6에 명시된 대로, 클라우드에 노출하기
전에 반드시 강화해야 한다.
"""

from __future__ import annotations

import os
from typing import Optional

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

SECRET_KEY = os.environ.get("SECRET_KEY", "change-this-before-any-real-deployment")
SESSION_COOKIE_NAME = "session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30일

_serializer = URLSafeTimedSerializer(SECRET_KEY, salt="job-apply-agent-session")


def create_session_token(user_id: str) -> str:
    return _serializer.dumps({"user_id": user_id})


def verify_session_token(token: str) -> Optional[str]:
    try:
        data = _serializer.loads(token, max_age=SESSION_MAX_AGE)
    except (BadSignature, SignatureExpired):
        return None
    return data.get("user_id")
