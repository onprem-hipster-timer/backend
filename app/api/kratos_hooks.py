"""
Kratos 훅 수신 엔드포인트 (/internal/kratos/hooks/*)

게스트를 켠 Kratos 설정의 web_hook이 호출한다 (https://onprem-hipster-timer.github.io/auth/features/guest/). 공개 OpenAPI 스키마에 넣지 않는다.

- GUEST_ENABLED가 꺼져 있으면 404 (토큰 확인보다 먼저)
- Authorization: Bearer <JWT>를 회원 토큰과 같은 발급자·서명 키로 검증한다 (app/core/auth/client.py). 토큰이 없거나
  서명·발급자·만료가 맞지 않으면 401, aud에 KRATOS_HOOK_JWT_AUDIENCE가 없거나 sub가 KRATOS_HOOK_JWT_SUBJECTS에 없으면 403
- 허용은 200 `{}`, 거절은 403과 Kratos 메시지 형식(`messages`). Kratos는 거절을 플로우 메시지로 돌려준다

POST /internal/kratos/hooks/login: 게스트의 로그인(password) 직후. 게스트 행이 있고 접근 정책이 허용해야 한다
  (app/domain/guest/service.py login_allowed). Kratos 설정은 회원 로그인에서 이 훅을 부르지 않고,
  회원은 그 뒤의 require_verified_address가 판정한다. 게스트가 아닌 요청은 허용한다
POST /internal/kratos/hooks/settings/{method}: 설정 저장 직전 (profile, password, oidc).
  게스트는 로그인 식별자(handle)를 그대로 둔 이름 변경만 된다 (settings_change_allowed)

테스트: tests/domain/guest/test_kratos_hooks.py
"""
from typing import Any, Literal

from fastapi import APIRouter, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import app.core.config as app_config
from app.core.auth.audience import ANY_AUDIENCE
from app.core.auth.client import oidc_client, token_audiences
from app.domain.guest import service

# 거절 메시지의 Kratos text id
REFUSED_MESSAGE_ID = 4000001

router = APIRouter(prefix="/internal/kratos/hooks", include_in_schema=False)


class LoginHookBody(BaseModel):
    identity_id: str
    schema_id: str | None = None


class SettingsHookBody(BaseModel):
    identity_id: str
    schema_id: str | None = None
    traits: dict[str, Any] = {}


async def _authorize(authorization: str | None) -> None:
    """서명·발급자·만료는 verify_token이 보고(401), aud와 sub는 여기서 본다(403)"""
    settings = app_config.settings
    if not settings.GUEST_ENABLED:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    claims = await oidc_client.verify_token(token, ANY_AUDIENCE)
    if (
            settings.KRATOS_HOOK_JWT_AUDIENCE not in token_audiences(claims)
            or claims.get("sub") not in settings.kratos_hook_jwt_subjects
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN)


def _allowed() -> JSONResponse:
    return JSONResponse({}, status_code=status.HTTP_200_OK)


def _refused(message_id: int, text: str) -> JSONResponse:
    return JSONResponse(
        {
            "messages": [
                {
                    "instance_ptr": "#/",
                    "messages": [{"id": message_id, "text": text, "type": "error", "context": {}}],
                }
            ]
        },
        status_code=status.HTTP_403_FORBIDDEN,
    )


@router.post("/login")
async def login_hook(
        body: LoginHookBody,
        authorization: str | None = Header(default=None),
) -> JSONResponse:
    await _authorize(authorization)
    if await service.login_allowed(body.identity_id, body.schema_id):
        return _allowed()
    return _refused(REFUSED_MESSAGE_ID, "This guest account cannot sign in.")


@router.post("/settings/{method}")
async def settings_hook(
        method: Literal["profile", "password", "oidc"],
        body: SettingsHookBody,
        authorization: str | None = Header(default=None),
) -> JSONResponse:
    await _authorize(authorization)
    if await service.settings_change_allowed(method, body.identity_id, body.schema_id, body.traits):
        return _allowed()
    return _refused(REFUSED_MESSAGE_ID, "Guest accounts can only change their name.")
