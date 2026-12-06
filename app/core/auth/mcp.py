"""
MCP 토큰 인증과 scope 확인

MCP 경로는 McpRoute로 만든 경로다 (APIRouter(route_class=McpRoute)). aud에 MCP_RESOURCE가 있는 토큰(MCP 토큰)은
MCP 경로에서만 받고, 그 밖의 경로는 OIDCClient.verify_token의 기본 audience 검사가 401로 거절한다.

- McpRoute: 모든 경로가 get_mcp_user를 거친다 (경로 함수가 사용자를 받으려면 Depends(get_mcp_user)를 함께 쓴다. 검증은 한 번)
- get_mcp_user: MCP 경로의 인증 의존성. MCP 토큰을 검증하고 회원(ensure_member)과 읽기 scope를 확인한다
- require_mcp_write_scope: get_db_transactional이 쓰기 세션을 내주기 전에 부른다. MCP 경로와 GET이 아닌 MCP 도구 호출이면 쓰기 scope까지 확인한다
- McpRoute.writes: 요청이 데이터를 바꾸는지. 바꾸는 요청이면 get_mcp_user가 읽기·쓰기 scope를 함께 확인한다
- mcp_tool_user: MCP 도구 호출(app/mcp/tools.py가 앱에 넘긴 REST 요청)의 사용자. 요청 상태(ASGI scope의 state)에서만 읽는다.
  AuthMiddleware는 이 사용자를 그 요청의 사용자로 쓴다
- MCP_RESOURCE가 비어 있으면 MCP 경로는 404
- OIDC_ENABLED=false면 mock 사용자이고 scope를 보지 않는다

scope는 토큰에서만 읽는다. scp 클레임(문자열 목록)이나 scope 클레임(공백으로 나눈 문자열, RFC 9068).
401과 403의 WWW-Authenticate에는 보호 리소스 메타데이터 주소(resource_metadata, RFC 9728 5.1)가 들어간다.
scope가 모자라면 403과 WWW-Authenticate: Bearer error="insufficient_scope", scope="<그 요청에 필요한 scope 전부>",
resource_metadata="..." (RFC 6750 3.1)

테스트: tests/core/test_auth_mcp.py
"""
from typing import Any
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, status
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import HTTPConnection

import app.core.config as app_config
from app.core.auth.audience import AudiencePolicy
from app.core.auth.dependencies import ensure_member, security, verify_access_token
from app.core.auth.model import CurrentUser

# MCP 서버의 경로 (app/mcp/server.py). AuthMiddleware와 RateLimitMiddleware가 이 경로의 요청을 MCP 토큰의 사용자로 센다
MCP_PATH = "/mcp"
# 보호 리소스 메타데이터의 well-known 경로 (RFC 9728 3)
PROTECTED_RESOURCE_WELL_KNOWN = "/.well-known/oauth-protected-resource"


# MCP 도구 호출의 사용자를 담는 요청 상태의 키. app/mcp/tools.py만 넣는다
MCP_TOOL_USER = "mcp_tool_user"


def mcp_audience_policy(settings: Any) -> AudiencePolicy:
    """MCP 토큰의 규칙. aud에 MCP_RESOURCE가 있어야 한다"""
    return AudiencePolicy(required=settings.MCP_RESOURCE)


def is_mcp_route(connection: HTTPConnection) -> bool:
    """요청이 맞은 경로가 McpRoute면 True"""
    return isinstance(connection.scope.get("route"), McpRoute)


def mcp_tool_user(connection: HTTPConnection) -> CurrentUser | None:
    """MCP 도구 호출이면 /mcp에서 검증한 사용자, 아니면 None. 헤더·쿼리는 보지 않는다"""
    return connection.scope.get("state", {}).get(MCP_TOOL_USER)


def is_mcp_read_call(connection: HTTPConnection) -> bool:
    """MCP 도구 호출이고 GET이면 True (읽기 도구)"""
    return mcp_tool_user(connection) is not None and connection.scope.get("method") == "GET"


def token_scopes(claims: dict[str, Any]) -> frozenset[str]:
    """토큰의 scope. scp가 문자열 목록이면 그것, 아니면 scope가 문자열일 때 공백으로 나눈 것. 그 밖에는 빈 집합"""
    scp = claims.get("scp")
    if isinstance(scp, list) and all(isinstance(item, str) for item in scp):
        return frozenset(scp)
    scope = claims.get("scope")
    if isinstance(scope, str):
        return frozenset(scope.split())
    return frozenset()


def resource_metadata_url() -> str:
    """MCP_RESOURCE의 보호 리소스 메타데이터 주소. 호스트와 경로 사이에 well-known 경로를 넣는다 (RFC 9728 3.1)"""
    parts = urlsplit(app_config.settings.MCP_RESOURCE)
    return f"{parts.scheme}://{parts.netloc}{PROTECTED_RESOURCE_WELL_KNOWN}{parts.path}"


def _challenge(**params: str) -> dict[str, str]:
    """WWW-Authenticate: Bearer 헤더. 매개변수는 넣은 순서대로, resource_metadata는 맨 끝에 붙인다"""
    params["resource_metadata"] = resource_metadata_url()
    return {"WWW-Authenticate": "Bearer " + ", ".join(f'{name}="{value}"' for name, value in params.items())}


def _all_scopes() -> str:
    settings = app_config.settings
    return f"{settings.MCP_READ_SCOPE} {settings.MCP_WRITE_SCOPE}"


def _insufficient_scope(*required: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Insufficient scope",
        headers=_challenge(error="insufficient_scope", scope=" ".join(required)),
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
    if not settings.MCP_RESOURCE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    if not settings.OIDC_ENABLED:
        user = CurrentUser.mock()
    else:
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authorization header missing",
                headers=_challenge(scope=_all_scopes()),
            )
        try:
            user = await verify_access_token(credentials.credentials, mcp_audience_policy(settings))
        except HTTPException as e:
            if e.status_code == status.HTTP_401_UNAUTHORIZED:
                e.headers = _challenge(error="invalid_token", scope=_all_scopes())
            raise
        ensure_member(user)
        required = [settings.MCP_READ_SCOPE]
        if await connection.scope["route"].writes(connection):
            required.append(settings.MCP_WRITE_SCOPE)
        if not set(required) <= token_scopes(user.raw_claims):
            raise _insufficient_scope(*required)

    connection.state.mcp_user = user
    return user


async def get_mcp_user(
        connection: HTTPConnection,
        credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser:
    """FastAPI Dependency: MCP 경로의 인증. MCP 토큰의 회원을 돌려준다

    - MCP_RESOURCE가 비어 있으면 404
    - 토큰이 없거나 검증에 실패하면 401 (Bearer error="invalid_token"은 검증 실패일 때만). 헤더의 scope는 읽기·쓰기 scope
    - 게스트 토큰은 403, schema_id 클레임이 없으면 401 (ensure_member)
    - 읽기 scope가 없으면 403 insufficient_scope. 경로의 writes가 True인 요청은 읽기·쓰기 scope를 함께 확인하고 둘 다 요구한다
    MCP 경로가 아닌 곳에서 쓰면 RuntimeError (MCP 토큰은 MCP 경로에서만 받는다)
    """
    if not is_mcp_route(connection):
        raise RuntimeError("get_mcp_user는 McpRoute 경로에서만 쓴다")
    return await _authenticate(connection, credentials)


async def require_mcp_write_scope(connection: HTTPConnection) -> None:
    """MCP 경로와 GET이 아닌 MCP 도구 호출은 쓰기 scope가 있는 MCP 토큰만 통과시킨다. 그 밖의 요청은 보지 않는다

    MCP 경로는 그 경로의 인증(get_mcp_user)과 같은 확인을 먼저 하므로 의존성 순서와 상관없이 같은 결과다.
    GET인 MCP 도구 호출은 읽기 세션을 받는다 (app/db/session.py get_db_transactional).
    쓰기 scope가 없으면 403 insufficient_scope이고 scope에는 읽기·쓰기 scope를 함께 담는다
    """
    if is_mcp_route(connection):
        user = await _authenticate(connection, await security(connection))
    else:
        user = mcp_tool_user(connection)
        if user is None or is_mcp_read_call(connection):
            return
    settings = app_config.settings
    if settings.OIDC_ENABLED and settings.MCP_WRITE_SCOPE not in token_scopes(user.raw_claims):
        raise _insufficient_scope(settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE)


class McpRoute(APIRoute):
    """MCP 경로. 경로의 의존성 맨 앞에 get_mcp_user를 넣는다"""

    def __init__(self, path: str, endpoint, *, dependencies=None, **kwargs) -> None:
        super().__init__(path, endpoint, dependencies=[Depends(get_mcp_user), *(dependencies or [])], **kwargs)

    async def writes(self, connection: HTTPConnection) -> bool:
        """요청이 데이터를 바꾸면 True. 하위 클래스가 요청 본문으로 가린다. 토큰을 검증한 뒤에만 불린다"""
        return False
