"""
MCP 토큰 인증과 scope 확인

aud에 MCP_RESOURCE가 있는 토큰(MCP 토큰)은 MCP 서버(/mcp, app/mcp/server.py)에서만 받고, 그 밖의 경로는
OIDCClient.verify_token의 기본 audience 검사가 401로 거절한다.

- authenticate_mcp: /mcp 요청의 사용자. MCP 토큰을 검증하고 회원(ensure_member)만 통과시킨다
- require_mcp_scopes: /mcp 요청의 scope 확인. 읽기 scope, 쓰기 도구를 부르면 읽기 scope와 그 도구의 scope
  (공개 범위 도구는 공개 범위 scope, 그 밖의 쓰기 도구는 쓰기 scope, app/mcp/common/bind.py BoundTool.scope)
- require_mcp_write_scope: get_db_transactional이 쓰기 세션을 내주기 전에 부른다. GET이 아닌 MCP 도구 호출이면 그 도구의 scope를 확인한다
- mcp_tool_user: MCP 도구 호출(app/mcp/common/call.py가 앱에 넘긴 REST 요청)의 사용자. 요청 상태(ASGI scope의 state)에서만 읽는다.
  AuthMiddleware는 이 사용자를 그 요청의 사용자로 쓴다
- OIDC_ENABLED=false면 mock 사용자이고 scope를 보지 않는다

scope는 토큰에서만 읽는다. scp 클레임(문자열 목록)이나 scope 클레임(공백으로 나눈 문자열, RFC 9068).
401과 403의 WWW-Authenticate에는 보호 리소스 메타데이터 주소(resource_metadata, RFC 9728 5.1)가 들어간다.
scope가 모자라면 403과 WWW-Authenticate: Bearer error="insufficient_scope", scope="<그 요청에 필요한 scope 전부>",
error_description="<없는 권한과 다시 연결하는 방법>", resource_metadata="..." (RFC 6750 3.1). detail도 같은 설명이다

테스트: tests/core/test_auth_mcp.py, tests/mcp/
"""
from typing import Any
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from starlette.requests import HTTPConnection

import app.core.config as app_config
from app.core.auth.audience import AudiencePolicy
from app.core.auth.client import token_audiences
from app.core.auth.dependencies import ensure_member, security, verify_access_token
from app.core.auth.model import CurrentUser

# MCP 서버의 경로 (app/mcp/server.py). AuthMiddleware와 RateLimitMiddleware가 이 경로의 요청을 MCP 토큰의 사용자로 센다
MCP_PATH = "/mcp"
# 보호 리소스 메타데이터의 well-known 경로 (RFC 9728 3)
PROTECTED_RESOURCE_WELL_KNOWN = "/.well-known/oauth-protected-resource"


# MCP 도구 호출의 사용자와 그 도구가 읽기 scope에 더해 요구하는 scope를 담는 요청 상태의 키. app/mcp/common/call.py만 넣는다
MCP_TOOL_USER = "mcp_tool_user"
MCP_TOOL_SCOPE = "mcp_tool_scope"


def mcp_audience_policy(settings: Any) -> AudiencePolicy:
    """MCP 토큰의 규칙. aud에 MCP_RESOURCE가 있어야 한다"""
    return AudiencePolicy(required=settings.MCP_RESOURCE)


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
    """401에 알리는 scope. 읽기·쓰기·공개 범위 scope다"""
    return " ".join(app_config.settings.mcp_scopes)


def _missing_permission_text(missing: set[str]) -> str:
    """토큰에 없는 scope(missing)의 권한과 그 권한을 얻는 방법. MCP 클라이언트가 사용자에게 전하는 설명이다

    error_description에 그대로 넣으므로 큰따옴표·역슬래시 없는 ASCII로만 쓴다 (RFC 6750 3). 주소는 기동할 때 확인한다
    """
    settings = app_config.settings
    read = ["read permission"] if settings.MCP_READ_SCOPE in missing else []
    # 승인 화면에서 켜고 끄는 권한. 읽기 권한은 승인하면 늘 있다
    optional = [label for scope, label in (
        (settings.MCP_WRITE_SCOPE, "write permission"),
        (settings.MCP_VISIBILITY_SCOPE, "permission to change who can see items"),
    ) if scope in missing]
    at = f" at {settings.MCP_CONNECTED_APPS_URL}" if settings.MCP_CONNECTED_APPS_URL else ""
    reconnect = (
        f"turn on {' and '.join(optional)} on the approval screen when connecting again" if optional else "connect again"
    )
    return (
        f"This connection was approved without {' and '.join(read + optional)}. Permissions are chosen when the "
        f"connection is approved and cannot be changed afterwards. The user can disconnect it{at} and {reconnect}. "
        "A token issued earlier stays valid until it expires, so if this error continues after that, disconnecting "
        "this server in this app and connecting again clears it."
    )


def _insufficient_scope(user: CurrentUser, *required: str) -> HTTPException:
    """required 중 user의 토큰에 없는 scope가 있을 때의 403"""
    description = _missing_permission_text(set(required) - token_scopes(user.raw_claims))
    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=description,
        headers=_challenge(error="insufficient_scope", scope=" ".join(required), error_description=description),
    )


def _invalid_token(e: HTTPException) -> HTTPException:
    """검증하지 못한 토큰의 401에 error="invalid_token" 요구를 붙인다. 401이 아니면 그대로 둔다"""
    if e.status_code == status.HTTP_401_UNAUTHORIZED:
        e.headers = _challenge(error="invalid_token", scope=_all_scopes())
    return e


async def authenticate_mcp(connection: HTTPConnection) -> CurrentUser:
    """/mcp 요청의 사용자. MCP 토큰의 회원이다

    - OIDC_ENABLED=false면 mock 사용자
    - Bearer 토큰이 없으면 401. WWW-Authenticate에 error가 없다 (RFC 6750 3.1)
    - 검증(서명·iss·exp·aud에 MCP_RESOURCE)에 실패하거나 schema_id 클레임이 없으면 401 error="invalid_token".
      JWKS를 받지 못하면 503
    - 게스트 토큰은 403 (ensure_member)
    401의 WWW-Authenticate의 scope는 읽기·쓰기·공개 범위 scope다.
    AuthMiddleware가 검증해 둔 사용자는 aud에 MCP_RESOURCE가 있을 때만 쓰고, 아니면 토큰을 다시 검증한다
    """
    settings = app_config.settings
    if not settings.OIDC_ENABLED:
        return CurrentUser.mock()
    user = connection.scope.get("state", {}).get("current_user")
    # AuthMiddleware가 앱 토큰의 규칙으로 검증한 사용자는 쓰지 않는다
    if user is not None and not mcp_audience_policy(settings).accepts(token_audiences(user.raw_claims)):
        user = None
    if user is None:
        credentials = await security(connection)
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authorization header missing",
                headers=_challenge(scope=_all_scopes()),
            )
        try:
            user = await verify_access_token(credentials.credentials, mcp_audience_policy(settings))
        except HTTPException as e:
            raise _invalid_token(e)
    try:
        return ensure_member(user)
    except HTTPException as e:
        raise _invalid_token(e)


def lacks_mcp_scopes(user: CurrentUser) -> bool:
    """읽기·쓰기·공개 범위 scope 중 하나라도 없으면 True. OIDC_ENABLED=false면 False"""
    settings = app_config.settings
    return settings.OIDC_ENABLED and not set(settings.mcp_scopes) <= token_scopes(user.raw_claims)


def require_mcp_scopes(user: CurrentUser, scope: str | None) -> None:
    """읽기 scope가 없으면 403. scope(부르는 도구의 scope)가 있으면 읽기 scope와 함께 요구한다.
    OIDC_ENABLED=false면 보지 않는다"""
    settings = app_config.settings
    required = [settings.MCP_READ_SCOPE, *([scope] if scope else [])]
    if settings.OIDC_ENABLED and not set(required) <= token_scopes(user.raw_claims):
        raise _insufficient_scope(user, *required)


async def require_mcp_write_scope(connection: HTTPConnection) -> None:
    """GET이 아닌 MCP 도구 호출은 그 도구의 scope(요청 상태 MCP_TOOL_SCOPE)가 있는 MCP 토큰의 사용자만 통과시킨다.
    그 밖의 요청은 보지 않는다

    /mcp가 도구를 실행하기 전에 같은 확인을 하고, 쓰기 세션을 내주기 전에 한 번 더 한다.
    GET인 MCP 도구 호출은 읽기 세션을 받는다 (app/db/session.py get_db_transactional).
    그 scope가 없으면 403 insufficient_scope이고 scope에는 읽기 scope와 그 도구의 scope를 함께 담는다
    """
    user = mcp_tool_user(connection)
    if user is None or is_mcp_read_call(connection):
        return
    settings = app_config.settings
    scope = connection.scope["state"][MCP_TOOL_SCOPE]
    if settings.OIDC_ENABLED and scope not in token_scopes(user.raw_claims):
        raise _insufficient_scope(user, settings.MCP_READ_SCOPE, scope)
