"""
MCP 토큰 인증과 scope 확인

MCP 경로는 McpRoute로 만든 경로다 (APIRouter(route_class=McpRoute)). aud에 MCP_AUDIENCE가 있는 토큰(MCP 토큰)은
MCP 경로에서만 받고, 그 밖의 경로는 OIDCClient.verify_token의 기본 audience 검사가 401로 거절한다.

- McpRoute: 모든 경로가 get_mcp_user를 거친다 (경로 함수가 사용자를 받으려면 Depends(get_mcp_user)를 함께 쓴다. 검증은 한 번)
- get_mcp_user: MCP 경로의 인증 의존성. MCP 토큰을 검증하고 회원(ensure_member)과 읽기 scope를 확인한다
- require_mcp_write_scope: get_db_transactional이 쓰기 세션을 내주기 전에 부른다. MCP 경로면 쓰기 scope까지 확인한다
- MCP_AUDIENCE가 비어 있으면 MCP 경로는 404
- OIDC_ENABLED=false면 mock 사용자이고 scope를 보지 않는다

scope는 토큰에서만 읽는다. scp 클레임(문자열 목록)이나 scope 클레임(공백으로 나눈 문자열, RFC 9068).
scope가 모자라면 403과 WWW-Authenticate: Bearer error="insufficient_scope", scope="<그 요청에 필요한 scope 전부>"
(RFC 6750 3.1)

테스트: tests/core/test_auth_mcp.py
"""
from typing import Any

from fastapi import Depends, HTTPException, status
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import HTTPConnection

import app.core.config as app_config
from app.core.auth.audience import AudiencePolicy
from app.core.auth.dependencies import ensure_member, security, verify_access_token
from app.core.auth.model import CurrentUser


def mcp_audience_policy(settings: Any) -> AudiencePolicy:
    """MCP 토큰의 규칙. aud에 MCP_AUDIENCE가 있어야 한다"""
    return AudiencePolicy(required=settings.MCP_AUDIENCE)


def is_mcp_route(connection: HTTPConnection) -> bool:
    """요청이 맞은 경로가 McpRoute면 True"""
    return isinstance(connection.scope.get("route"), McpRoute)


def token_scopes(claims: dict[str, Any]) -> frozenset[str]:
    """토큰의 scope. scp가 문자열 목록이면 그것, 아니면 scope가 문자열일 때 공백으로 나눈 것. 그 밖에는 빈 집합"""
    scp = claims.get("scp")
    if isinstance(scp, list) and all(isinstance(item, str) for item in scp):
        return frozenset(scp)
    scope = claims.get("scope")
    if isinstance(scope, str):
        return frozenset(scope.split())
    return frozenset()


def _insufficient_scope(*required: str) -> HTTPException:
    scope = " ".join(required)
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Insufficient scope",
        headers={"WWW-Authenticate": f'Bearer error="insufficient_scope", scope="{scope}"'},
    )


async def _authenticate(
        connection: HTTPConnection,
        credentials: HTTPAuthorizationCredentials | None,
) -> CurrentUser:
    """MCP 토큰을 검증해 사용자를 만든다. 결과는 요청 안에서 다시 쓴다 (get_mcp_user와 쓰기 세션 확인이 함께 쓴다)"""
    user = getattr(connection.state, "mcp_user", None)
    if user is not None:
        return user

    settings = app_config.settings
    if not settings.MCP_AUDIENCE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    if not settings.OIDC_ENABLED:
        user = CurrentUser.mock()
    else:
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authorization header missing",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            user = await verify_access_token(credentials.credentials, mcp_audience_policy(settings))
        except HTTPException as e:
            if e.status_code == status.HTTP_401_UNAUTHORIZED:
                e.headers = {"WWW-Authenticate": 'Bearer error="invalid_token"'}
            raise
        ensure_member(user)
        if settings.MCP_READ_SCOPE not in token_scopes(user.raw_claims):
            raise _insufficient_scope(settings.MCP_READ_SCOPE)

    connection.state.mcp_user = user
    return user


async def get_mcp_user(
        connection: HTTPConnection,
        credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser:
    """FastAPI Dependency: MCP 경로의 인증. MCP 토큰의 회원을 돌려준다

    - MCP_AUDIENCE가 비어 있으면 404
    - 토큰이 없으면 401 (WWW-Authenticate: Bearer), 검증에 실패하면 401 (Bearer error="invalid_token")
    - 게스트 토큰은 403, schema_id 클레임이 없으면 401 (ensure_member)
    - 읽기 scope가 없으면 403 insufficient_scope
    MCP 경로가 아닌 곳에서 쓰면 RuntimeError (MCP 토큰은 MCP 경로에서만 받는다)
    """
    if not is_mcp_route(connection):
        raise RuntimeError("get_mcp_user는 McpRoute 경로에서만 쓴다")
    return await _authenticate(connection, credentials)


async def require_mcp_write_scope(connection: HTTPConnection) -> None:
    """MCP 경로면 쓰기 scope가 있는 MCP 토큰만 통과시킨다. 그 밖의 경로는 보지 않는다

    MCP 경로의 인증(get_mcp_user)과 같은 확인을 먼저 하므로 의존성 순서와 상관없이 같은 결과다.
    쓰기 scope가 없으면 403 insufficient_scope이고 scope에는 읽기·쓰기 scope를 함께 담는다
    """
    if not is_mcp_route(connection):
        return
    user = await _authenticate(connection, await security(connection))
    settings = app_config.settings
    if settings.OIDC_ENABLED and settings.MCP_WRITE_SCOPE not in token_scopes(user.raw_claims):
        raise _insufficient_scope(settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE)


class McpRoute(APIRoute):
    """MCP 경로. 경로의 의존성 맨 앞에 get_mcp_user를 넣는다"""

    def __init__(self, path: str, endpoint, *, dependencies=None, **kwargs) -> None:
        super().__init__(path, endpoint, dependencies=[Depends(get_mcp_user), *(dependencies or [])], **kwargs)
