"""플랫폼 로그인 상태 조회 + 로그인 시작/확인.

executor.login()의 블로킹 input() 대신, 웹 UI에서는 start_login()으로 헤드풀
브라우저를 띄우고 즉시 응답받은 뒤, 사용자가 그 창에서 로그인을 마치면
confirm_login()을 호출해 세션을 저장하는 2단계 플로우를 쓴다. 둘 다 Playwright를
직접 건드리므로 asyncio.to_thread가 아니라 run_in_fresh_thread로 실행한다 -
asyncio.to_thread의 공유 스레드풀은 스레드를 재사용하는데, 아직 confirm 안 된
Playwright 인스턴스가 열려있는 동안 다른 Playwright 호출이 같은 스레드를
재사용하면 충돌한다 (실제로 겪은 버그 - src/async_utils.py 참고).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ...agents import executor as executor_agent
from ...async_utils import run_in_fresh_thread
from ...platforms.base import get_adapter, list_registered_platforms
from ..deps import get_current_user_id
from ..schemas import ConfirmLoginRequest, ConfirmLoginResponse, PlatformLoginStartResponse, PlatformStatusOut

router = APIRouter(prefix="/platforms", tags=["platforms"])


@router.get("", response_model=list[PlatformStatusOut])
async def list_platforms(user_id: str = Depends(get_current_user_id)) -> list[PlatformStatusOut]:
    out = []
    for name in list_registered_platforms():
        adapter = get_adapter(name, user_id=user_id)
        out.append(PlatformStatusOut(platform=name, logged_in=adapter.has_saved_session()))
    return out


@router.get("/{name}/login/status", response_model=PlatformStatusOut)
async def login_status(name: str, user_id: str = Depends(get_current_user_id)) -> PlatformStatusOut:
    if name not in list_registered_platforms():
        raise HTTPException(status_code=404, detail=f"'{name}' 플랫폼이 없습니다.")
    adapter = get_adapter(name, user_id=user_id)
    return PlatformStatusOut(platform=name, logged_in=adapter.has_saved_session())


@router.post("/{name}/login/start", response_model=PlatformLoginStartResponse)
async def start_login(name: str, user_id: str = Depends(get_current_user_id)) -> PlatformLoginStartResponse:
    if name not in list_registered_platforms():
        raise HTTPException(status_code=404, detail=f"'{name}' 플랫폼이 없습니다.")
    token, login_url = await run_in_fresh_thread(executor_agent.start_login, user_id, name)
    return PlatformLoginStartResponse(token=token, login_url=login_url)


@router.post("/{name}/login/confirm", response_model=ConfirmLoginResponse)
async def confirm_login(
    name: str, payload: ConfirmLoginRequest, user_id: str = Depends(get_current_user_id)
) -> ConfirmLoginResponse:
    try:
        path = await run_in_fresh_thread(executor_agent.confirm_login, payload.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ConfirmLoginResponse(storage_state_path=path)
