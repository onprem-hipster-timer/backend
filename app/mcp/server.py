"""
MCP 서버의 HTTP 경로

- POST /mcp: MCP Streamable HTTP. 인증과 scope는 McpEndpoint가 보고, MCP SDK의 앱(Server.streamable_http_app)은
  MCP 프로토콜(JSON-RPC, 판 협상, 본문 상한)만 처리한다
- GET /.well-known/oauth-protected-resource/mcp: 보호 리소스 메타데이터 (RFC 9728). 인증 없음

SDK 앱은 stateless·JSON 응답이라 요청 사이에 남기는 상태가 없다. 앱의 lifespan(run)이 만들고 세션 관리자를 돌린다.
2026-07-28 요청은 그 판의 단일 요청 처리로, 그 전 판(initialize 핸드셰이크)의 요청은 stateless 처리로 간다.

/mcp의 McpEndpoint가 SDK 앱보다 먼저 보는 것 (이 순서로)
- MCP_RESOURCE가 비어 있으면 두 경로 모두 404
- POST가 아니면 405 (Allow: POST)
- Origin 헤더가 있고 CORS_ALLOWED_ORIGINS에 없으면 403. 앞단을 거친 요청의 Host는 설정에서 알 수 없어 SDK의 Host·Origin 확인은 끈다
- 토큰 (authenticate_mcp, app/core/auth/mcp.py). 없으면 401, 검증하지 못하면 401 invalid_token, 게스트는 403.
  OIDC_ENABLED=false면 mock 사용자
- scope (require_mcp_scopes). 읽기 scope가 없으면 403, 쓰기 도구를 부르는 tools/call은 읽기 scope와 그 도구의 scope
  (BoundTool.scope. 공개 범위 도구는 공개 범위 scope, 그 밖의 쓰기 도구는 쓰기 scope)를 함께 요구한다.
  쓰기 도구 호출인지는 2026-07-28 요청은 Mcp-Method·Mcp-Name 헤더로(SDK가 본문과 다르면 400으로 거절한다),
  그 전 판 요청은 본문으로 가린다
도구는 여기서 정한 사용자로 실행한다.
도구 정의(tools/list)는 /mcp 요청을 받은 앱(요청 상태 MCP_APP)의 OpenAPI 문서로 만든다.

테스트: tests/mcp/
"""
from contextlib import asynccontextmanager
from functools import cache

import pydantic_core
from fastapi import APIRouter, FastAPI, HTTPException, status
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from mcp.server.lowlevel import Server
from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE, TransportSecuritySettings
from mcp.shared.inbound import MCP_METHOD_HEADER, MCP_NAME_HEADER, decode_header_value
from mcp_types import CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams
from mcp_types.version import HANDSHAKE_PROTOCOL_VERSIONS
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection, Request
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

import app.core.config as app_config
from app.core.auth.mcp import (
    MCP_PATH,
    PROTECTED_RESOURCE_WELL_KNOWN,
    authenticate_mcp,
    lacks_mcp_scopes,
    require_mcp_scopes,
)
from app.core.auth.model import CurrentUser
from app.mcp.common.bind import BoundTool, bind
from app.mcp.common.call import MCP_APP, call_tool
from app.mcp.registry import TOOLS


INSTRUCTIONS = (
    "Tools for the signed-in user's schedules and todos. "
    "Times are ISO 8601; results are in UTC unless the timezone argument is given. "
    "Before changing or deleting an item, find its id with a list or get tool. "
    "Results leave out fields without a value, created_at and updated_at, and owner_id and is_shared on the user's "
    "own items; pass full: true to a read tool only when the user needs one of those, for example to tell when an "
    "item was created or last changed. "
    "An error about the user's account comes with a hint; pass it on to the user. "
    "Changing an item's visibility requires the user's explicit permission."
)


# ============ SDK 서버 ============

@cache
def _tools(app: FastAPI) -> dict[str, BoundTool]:
    """app(/mcp 요청을 받은 앱)에 맞춘 도구 이름별 도구. REST 메서드·경로는 app의 경로에서, 도구 정의는 app의 OpenAPI 문서에서
    만든다. 도구의 REST 경로 함수가 한 번 붙어 있지 않거나 인자가 REST 경로와 다르면 ValueError

    tools/list, 도구 실행, 쓰기 도구 호출 가리기가 함께 쓴다. OpenAPI 문서는 앱의 문서 설정(버전 숨기기, 문서 끄기)과 상관없이
    경로에서 만든다
    """
    openapi = get_openapi(title=app.title, version=app.version or "", routes=app.routes)
    return {name: bind(entry, app.routes, openapi) for name, entry in TOOLS.items()}


async def _list_tools(ctx, params: PaginatedRequestParams | None) -> ListToolsResult:
    return ListToolsResult(tools=[entry.definition for entry in _tools(ctx.request.scope["state"][MCP_APP]).values()])


# McpEndpoint가 정한 /mcp 요청의 사용자를 담는 요청 상태의 키
MCP_USER = "mcp_user"


def _tool_user(request: Request) -> CurrentUser:
    """도구를 실행하는 사용자. McpEndpoint가 정한 사용자다"""
    return request.scope["state"][MCP_USER]


async def _call_tool(ctx, params: CallToolRequestParams) -> CallToolResult:
    tools = _tools(ctx.request.scope["state"][MCP_APP])
    return await call_tool(tools, params.name, params.arguments, ctx.request, _tool_user(ctx.request))


server = Server(
    app_config.settings.APP_NAME,
    instructions=INSTRUCTIONS,
    on_list_tools=_list_tools,
    on_call_tool=_call_tool,
)


def _sdk_app() -> ASGIApp:
    """SDK 앱. 인증 없이 MCP 프로토콜만 처리하고, 본문 상한(413)도 SDK가 본다"""
    return server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        max_request_body_size=DEFAULT_MAX_REQUEST_BODY_SIZE,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


# ============ 쓰기 도구 가리기 ============

def _modern(scope: Scope) -> bool:
    """SDK가 2026-07-28 처리(헤더와 본문을 맞춰 본다)로 보내는 요청이면 True. SDK와 같이 첫 MCP-Protocol-Version 헤더로 가린다

    mcp/server/streamable_http_manager.py의 _handle_request와 같은 판정이다
    """
    version = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"mcp-protocol-version"), None)
    return version is not None and version not in HANDSHAKE_PROTOCOL_VERSIONS


def called_tool_by_headers(scope: Scope) -> str | None:
    """2026-07-28 요청의 Mcp-Method·Mcp-Name 헤더가 tools/call이면 그 도구 이름

    SDK는 헤더가 본문과 다르면 실행하지 않는다 (HEADER_MISMATCH). 풀지 못한 Mcp-Name은 None이다
    """
    headers = Headers(scope=scope)
    if headers.get(MCP_METHOD_HEADER) != "tools/call":
        return None
    return decode_header_value(headers.get(MCP_NAME_HEADER))


def called_tool(body: bytes) -> str | None:
    """그 전 판 요청의 본문이 tools/call이면 그 도구 이름. SDK의 그 전 판 처리와 같이 pydantic_core.from_json으로 읽는다"""
    try:
        message = pydantic_core.from_json(body)
    except (ValueError, RecursionError):
        return None
    if not isinstance(message, dict) or message.get("method") != "tools/call":
        return None
    params = message.get("params")
    name = params.get("name") if isinstance(params, dict) else None
    return name if isinstance(name, str) else None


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


# ============ /mcp ============

def _origin_allowed(origin: str) -> bool:
    allowed = app_config.settings.cors_origins
    return "*" in allowed or origin in allowed


async def _authorize(scope: Scope, receive: Receive) -> tuple[CurrentUser, Receive]:
    """요청의 사용자와, 본문을 읽었으면 그 본문을 다시 내주는 receive. 인증·scope가 모자라면 HTTPException

    읽기·쓰기·공개 범위 scope가 함께 있으면 쓰기 도구 호출인지 보지 않는다. 2026-07-28 요청은 헤더로, 그 전 판 요청은 본문으로 가린다.
    상한을 넘는 본문은 쓰기 도구 호출로 가리지 않는다 (SDK가 413으로 답한다)
    """
    user = await authenticate_mcp(HTTPConnection(scope))
    name = None
    if lacks_mcp_scopes(user) and _modern(scope):
        name = called_tool_by_headers(scope)
    elif lacks_mcp_scopes(user):
        body, receive = await _read_body(receive)
        name = called_tool(body) if body is not None else None
    # 모르는 도구는 SDK가 Invalid params로 답한다
    entry = _tools(scope["app"]).get(name) if name is not None else None
    require_mcp_scopes(user, entry.scope if entry is not None else None)
    return user, receive


class McpEndpoint:
    """/mcp의 ASGI 앱. 기능 꺼짐(404), 메서드(405), Origin(403), 인증(401·403·503), scope(403)를 본 뒤 SDK 앱에 넘긴다"""

    def __init__(self) -> None:
        self.sdk_app: ASGIApp | None = None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        response = None
        if not app_config.settings.MCP_RESOURCE or self.sdk_app is None:
            response = JSONResponse({"detail": "Not Found"}, status_code=status.HTTP_404_NOT_FOUND)
        elif scope["method"] != "POST":
            response = Response(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, headers={"Allow": "POST"})
        elif (origin := Request(scope).headers.get("origin")) is not None and not _origin_allowed(origin):
            response = PlainTextResponse("Invalid Origin header", status_code=status.HTTP_403_FORBIDDEN)
        else:
            try:
                user, receive = await _authorize(scope, receive)
            except HTTPException as e:
                response = JSONResponse({"detail": e.detail}, status_code=e.status_code, headers=e.headers)
        if response is not None:
            await response(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state[MCP_USER] = user
        # SDK 앱(Starlette)은 scope의 app을 자기로 바꾼다. 도구의 REST 요청은 이 요청을 받은 앱에 넘긴다
        state[MCP_APP] = scope["app"]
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

    resource는 MCP_RESOURCE 그대로다. 앞단이 경로 없는 공개 주소를 이 경로로 넘기면 그 주소의 메타데이터가 된다
    """
    settings = app_config.settings
    if not settings.MCP_RESOURCE:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    return {
        "resource": settings.MCP_RESOURCE,
        "authorization_servers": [settings.OIDC_ISSUER_URL],
        "scopes_supported": [settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE, settings.MCP_VISIBILITY_SCOPE],
        "bearer_methods_supported": ["header"],
    }


router = APIRouter()
# GET·DELETE도 McpEndpoint가 받아 기능 꺼짐(404)과 405를 가린다
router.routes.append(Route(MCP_PATH, endpoint, methods=["GET", "POST", "DELETE"], include_in_schema=False))
router.include_router(metadata_router)
