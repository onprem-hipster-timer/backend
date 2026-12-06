"""
MCP 서버의 HTTP 경로

- POST /mcp: MCP Streamable HTTP. get_mcp_user(McpRoute)가 토큰과 scope를 확인한 뒤 MCP SDK가 요청을 처리한다
- GET /.well-known/oauth-protected-resource/mcp: 보호 리소스 메타데이터 (RFC 9728). 인증 없음

요청마다 SDK의 세션 관리자를 새로 만들어 그 요청 하나만 처리한다(stateless, JSON 응답). 요청 사이에 남기는 상태가 없다.
2026-07-28 요청은 그 판의 단일 요청 처리로, 그 전 판(initialize 핸드셰이크)의 요청은 stateless 처리로 간다.
토큰 검증은 우리 것(get_mcp_user) 하나이고 SDK의 인증은 쓰지 않는다.

- MCP_RESOURCE가 비어 있으면 두 경로 모두 404
- POST가 아니면 405 (Allow: POST)
- Origin 헤더가 있고 CORS_ALLOWED_ORIGINS에 없으면 403 (Streamable HTTP의 Origin 확인)
- 본문이 SDK의 상한(4 MiB)을 넘으면 413
- 쓰기 도구를 부르는 tools/call은 도구를 실행하기 전에 읽기·쓰기 scope를 확인한다 (McpServerRoute.writes)

테스트: tests/mcp/
"""
import json
from functools import cache

import pydantic_core
from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE
from mcp_types import CallToolRequestParams, CallToolResult, ListToolsResult, PaginatedRequestParams
from starlette.requests import HTTPConnection
from starlette.types import Message

import app.core.config as app_config
from app.core.auth.mcp import MCP_PATH, PROTECTED_RESOURCE_WELL_KNOWN, McpRoute
from app.mcp.schema.dto import input_schema
from app.mcp.tools import TOOLS, call_tool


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


async def _call_tool(ctx, params: CallToolRequestParams) -> CallToolResult:
    return await call_tool(params.name, params.arguments, ctx.request)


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


# ============ 요청 본문 ============

async def mcp_body(connection: HTTPConnection) -> bytes:
    """요청 본문. 한 번 읽어 요청 상태에 두고, SDK의 상한을 넘으면 413"""
    body = getattr(connection.state, "mcp_body", None)
    if body is not None:
        return body
    length = connection.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > DEFAULT_MAX_REQUEST_BODY_SIZE:
        raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE)
    chunks = bytearray()
    async for chunk in connection.stream():
        chunks += chunk
        if len(chunks) > DEFAULT_MAX_REQUEST_BODY_SIZE:
            raise HTTPException(status_code=status.HTTP_413_CONTENT_TOO_LARGE)
    connection.state.mcp_body = body = bytes(chunks)
    return body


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


# ============ /mcp ============

def _origin_allowed(origin: str) -> bool:
    allowed = app_config.settings.cors_origins
    return "*" in allowed or origin in allowed


class McpServerRoute(McpRoute):
    """/mcp 경로. 기능 꺼짐(404), 메서드(405), Origin(403)을 인증보다 먼저 보고, 쓰기 도구 호출을 가린다"""

    async def writes(self, connection: HTTPConnection) -> bool:
        return calls_write_tool(await mcp_body(connection))

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route_handler(request: Request) -> Response:
            if not app_config.settings.MCP_RESOURCE:
                return JSONResponse({"detail": "Not Found"}, status_code=status.HTTP_404_NOT_FOUND)
            if request.method != "POST":
                return Response(status_code=status.HTTP_405_METHOD_NOT_ALLOWED, headers={"Allow": "POST"})
            origin = request.headers.get("origin")
            if origin is not None and not _origin_allowed(origin):
                return PlainTextResponse("Invalid Origin header", status_code=status.HTTP_403_FORBIDDEN)
            return await handler(request)

        return route_handler


mcp_router = APIRouter(route_class=McpServerRoute)


@mcp_router.api_route(MCP_PATH, methods=["GET", "POST", "DELETE"], include_in_schema=False)
async def mcp_endpoint(request: Request) -> Response:
    """인증을 거친 요청을 SDK에 넘기고 SDK의 응답을 그대로 돌려준다"""
    body = await mcp_body(request)
    replayed = False

    async def receive() -> Message:
        nonlocal replayed
        if not replayed:
            replayed = True
            return {"type": "http.request", "body": body, "more_body": False}
        return await request.receive()

    sent: list[Message] = []

    async def send(message: Message) -> None:
        sent.append(message)

    manager = StreamableHTTPSessionManager(app=server, json_response=True, stateless=True)
    async with manager.run():
        await manager.handle_request(request.scope, receive, send)

    start = next(message for message in sent if message["type"] == "http.response.start")
    response = Response(
        content=b"".join(message.get("body", b"") for message in sent if message["type"] == "http.response.body"),
        status_code=start["status"],
    )
    response.raw_headers = list(start.get("headers", []))
    return response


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
        "scopes_supported": [settings.MCP_READ_SCOPE, settings.MCP_WRITE_SCOPE],
        "bearer_methods_supported": ["header"],
    }


router = APIRouter()
router.include_router(mcp_router)
router.include_router(metadata_router)
