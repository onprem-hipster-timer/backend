"""
MCP 서버의 HTTP 경로

- POST /mcp: MCP Streamable HTTP. MCP SDK의 앱(Server.streamable_http_app)이 토큰 검증·읽기 scope·본문 상한·요청 처리를 한다
- GET /.well-known/oauth-protected-resource/mcp: 보호 리소스 메타데이터 (RFC 9728). 인증 없음

SDK 앱은 stateless·JSON 응답이라 요청 사이에 남기는 상태가 없다. 앱의 lifespan(run)이 기동할 때 설정으로 만들고 세션 관리자를 돌린다.
2026-07-28 요청은 그 판의 단일 요청 처리로, 그 전 판(initialize 핸드셰이크)의 요청은 stateless 처리로 간다.
토큰은 McpTokenVerifier(app/core/auth/mcp.py)가 검증한다. OIDC_ENABLED=false면 SDK 인증 없이 mock 사용자로 실행한다.

/mcp의 McpEndpoint가 SDK 앱보다 먼저 보는 것
- MCP_RESOURCE가 비어 있으면 두 경로 모두 404
- POST가 아니면 405 (Allow: POST)
- Origin 헤더가 있고 CORS_ALLOWED_ORIGINS에 없으면 403. SDK의 Origin 확인은 Host 확인과 함께만 켜지는데,
  앞단을 거친 요청의 Host는 설정에서 알 수 없어 SDK의 확인은 끈다
- 쓰기 도구를 부르는 tools/call은 토큰에 읽기·쓰기 scope가 함께 없으면 403이고 두 scope를 함께 알린다
  (SDK의 scope 확인은 경로 전체에 하나라서 도구마다 나누지 못한다)

테스트: tests/mcp/
"""
import json
from contextlib import asynccontextmanager
from functools import cache

import pydantic_core
from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from mcp.server.auth.settings import AuthSettings
from mcp.server.lowlevel import Server
from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE, TransportSecuritySettings
from mcp_types import CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams
from starlette.requests import Request
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import app.core.config as app_config
from app.core.auth.mcp import (
    MCP_PATH,
    PROTECTED_RESOURCE_WELL_KNOWN,
    McpTokenVerifier,
    insufficient_scope_challenge,
    token_scopes,
)
from app.core.auth.model import CurrentUser
from app.mcp.schema.dto import input_schema
from app.mcp.tools import MCP_APP, TOOLS, call_tool


INSTRUCTIONS = (
    "Tools for the signed-in user's schedules and todos. "
    "Times are ISO 8601; results are in UTC unless the timezone argument is given. "
    "Before changing or deleting an item, find its id with a list or get tool."
)


# ============ SDK 서버 ============

@cache
def _tool_definitions():
    return [entry.definition() for entry in TOOLS.values()]


async def _list_tools(ctx, params: PaginatedRequestParams | None) -> ListToolsResult:
    return ListToolsResult(tools=_tool_definitions())


def _tool_user(request: Request) -> CurrentUser:
    """도구를 실행하는 사용자. SDK 인증이 검증한 토큰의 사용자이고, OIDC_ENABLED=false면 mock 사용자다"""
    if not app_config.settings.OIDC_ENABLED:
        return CurrentUser.mock()
    return request.scope["user"].access_token.user


async def _call_tool(ctx, params: CallToolRequestParams) -> CallToolResult:
    return await call_tool(params.name, params.arguments, ctx.request, _tool_user(ctx.request))


def _tool_input_schema(name: str) -> dict | None:
    entry = TOOLS.get(name)
    return None if entry is None else input_schema(entry.arguments)


server = Server(
    app_config.settings.APP_NAME,
    instructions=INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
    get_tool_input_schema=_tool_input_schema,
)


def _sdk_app() -> ASGIApp:
    """설정으로 SDK 앱을 만든다. 본문 상한(413)과 토큰 검증·읽기 scope(401·403)는 SDK가 한다"""
    settings = app_config.settings
    auth = {}
    if settings.OIDC_ENABLED:
        auth = {
            "auth": AuthSettings(
                issuer_url=settings.OIDC_ISSUER_URL,
                resource_server_url=settings.MCP_RESOURCE,
                required_scopes=[settings.MCP_READ_SCOPE],
                # aud는 McpTokenVerifier가 확인한다
                validate_token_resource=False,
            ),
            "token_verifier": McpTokenVerifier(),
        }
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=DEFAULT_MAX_REQUEST_BODY_SIZE,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        **auth,
    )


# ============ 쓰기 도구 가리기 ============

def calls_write_tool(body: bytes) -> bool:
    """본문이 쓰기 도구를 부르는 tools/call이면 True

    SDK는 판에 따라 json.loads와 pydantic_core.from_json으로 본문을 읽는다. 둘 중 하나로라도 쓰기 도구 호출이면 True
    """
    for parse in (json.loads, pydantic_core.from_json):
        try:
            message = parse(body)
        except (ValueError, RecursionError):
            continue
        if not isinstance(message, dict) or message.get("method") != "tools/call":
            continue
        params = message.get("params")
        name = params.get("name") if isinstance(params, dict) else None
        entry = TOOLS.get(name) if isinstance(name, str) else None
        if entry is not None and entry.writes:
            return True
    return False


async def _read_body(receive: Receive) -> tuple[bytes | None, Receive]:
    """본문과, 읽은 메시지를 다시 내주는 receive. 본문이 SDK의 상한을 넘으면 None (SDK가 413으로 답한다)"""
    messages: list[Message] = []
    size = 0
    while True:
        message = await receive()
        messages.append(message)
        if message["type"] != "http.request":
            break
        size += len(message.get("body", b""))
        if size > DEFAULT_MAX_REQUEST_BODY_SIZE or not message.get("more_body", False):
            break
    complete = size <= DEFAULT_MAX_REQUEST_BODY_SIZE and messages[-1]["type"] == "http.request"
    body = b"".join(message.get("body", b"") for message in messages) if complete else None
    pending = iter(messages)

    async def replay() -> Message:
        return next(pending, None) or await receive()

    return body, replay


def _lacks_write_scopes(scope: Scope) -> bool:
    """토큰을 검증한 요청이고 읽기·쓰기 scope 중 하나라도 없으면 True

    AuthMiddleware가 /mcp의 토큰을 MCP_RESOURCE로 검증해 둔 사용자를 쓴다. 검증하지 못한 토큰은 SDK가 401로 답한다
    """
    settings = app_config.settings
    user = scope.get("state", {}).get("current_user")
    required = {settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE}
    return settings.OIDC_ENABLED and user is not None and not required <= token_scopes(user.raw_claims)


# ============ /mcp ============

def _origin_allowed(origin: str) -> bool:
    allowed = app_config.settings.cors_origins
    return "*" in allowed or origin in allowed


class McpEndpoint:
    """/mcp의 ASGI 앱. 기능 꺼짐(404), 메서드(405), Origin(403), 쓰기 도구의 scope(403)를 본 뒤 SDK 앱에 넘긴다"""

    def __init__(self) -> None:
        self.sdk_app: ASGIApp | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not app_config.settings.MCP_RESOURCE or self.sdk_app is None:
            response = JSONResponse({"detail": "Not Found"}, status_code=status.HTTP_404_NOT_FOUND)
        elif scope["method"] != "POST":
            response = Response(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, headers={"Allow": "POST"})
        elif (origin := Request(scope).headers.get("origin")) is not None and not _origin_allowed(origin):
            response = PlainTextResponse("Invalid Origin header", status_code=status.HTTP_403_FORBIDDEN)
        else:
            response = None
            if _lacks_write_scopes(scope):
                body, receive = await _read_body(receive)
                if body is not None and calls_write_tool(body):
                    response = JSONResponse(
                        {"detail": "Insufficient scope"},
                        status_code=status.HTTP_403_FORBIDDEN,
                        headers=insufficient_scope_challenge(),
                    )
        if response is not None:
            await response(scope, receive, send)
            return
        # SDK 앱(Starlette)은 scope의 app을 자기로 바꾼다. 도구의 REST 요청은 이 요청을 받은 앱에 넘긴다
        scope.setdefault("state", {})[MCP_APP] = scope["app"]
        await self.sdk_app(scope, receive, send)


endpoint = McpEndpoint()


@asynccontextmanager
async def run():
    """앱의 lifespan에서 SDK 앱을 만들고 세션 관리자를 돌린다. MCP_RESOURCE가 비어 있으면 아무것도 하지 않는다"""
    if not app_config.settings.MCP_RESOURCE:
        yield
        return
    endpoint.sdk_app = _sdk_app()
    try:
        async with server.session_manager.run():
            yield
    finally:
        endpoint.sdk_app = None


# ============ 보호 리소스 메타데이터 ============

metadata_router = APIRouter()


@metadata_router.get(PROTECTED_RESOURCE_WELL_KNOWN + MCP_PATH, include_in_schema=False)
def protected_resource_metadata() -> dict:
    """보호 리소스 메타데이터 (RFC 9728 2). /mcp 경로에 맞춘 경로(RFC 9728 3.1)에서 준다

    resource는 MCP_RESOURCE 그대로다. 앞단이 경로 없는 공개 주소를 이 경로로 넘기면 그 주소의 메타데이터가 된다.
    SDK의 메타데이터 경로는 MCP_RESOURCE의 경로를 따르고 scope를 SDK가 요구하는 것(읽기)만 알리므로 쓰지 않는다
    """
    settings = app_config.settings
    if not settings.MCP_RESOURCE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return {
        "resource": settings.MCP_RESOURCE,
        "authorization_servers": [settings.OIDC_ISSUER_URL],
        "scopes_supported": [settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE],
        "bearer_methods_supported": ["header"],
    }


router = APIRouter()
# GET·DELETE도 McpEndpoint가 받아 기능 꺼짐(404)과 405를 가린다
router.routes.append(Route(MCP_PATH, endpoint, methods=["GET", "POST", "DELETE"], include_in_schema=False))
router.include_router(metadata_router)
