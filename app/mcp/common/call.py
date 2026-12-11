"""
MCP 도구의 실행 (call_tool)

도구를 부르면 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과로 답한다 (result.py).
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py).
  도구의 scope(BoundTool.scope)도 요청 상태(MCP_TOOL_SCOPE)로 넘겨 쓰기 세션을 내주기 전에 확인한다
- 요청은 /mcp 요청을 받은 앱(요청 상태 MCP_APP, app/mcp/server.py가 넣는다)에 넘긴다
- REST 요청은 httpx의 ASGITransport로 앱에 넘긴다. 바깥 요청의 헤더(인증·본문 헤더 빼고)와 클라이언트 주소를 그대로 쓴다
- 경로 자리의 인자는 UUID이거나 enum의 값 그대로다 (BoundTool.path_enums). 그렇지 않은 값은 REST 요청 없이 REST와 같은
  422 오류(loc ["path", 이름])라 /나 .. 같은 값이 다른 자리나 다른 경로로 넘어가지 않는다
- body_input(BodyInput, app/mcp/common/dto.py)은 본문 인자 중 MCP가 해석하는 부분이다 (예: 종일 일정의 all_day).
  그 DTO로 본문을 검증하고, MCP 전용 필드를 빼고, fill()이 돌려준 필드를 채워 REST에 넘긴다.
  검증 오류는 본문 인자 이름 아래 위치의 422, 도메인 예외는 REST처럼 그 status_code와 detail의 오류다
- 모르는 인자가 있거나 경로 자리의 인자가 없거나 UUID·enum의 값이 아니거나 local 인자나 body_input이 틀리면 REST 요청 없이 오류다.
  그 밖의 입력 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다
- REST가 오류로 답하면 isError 결과다. 내용은 REST 응답의 status_code와 detail(도메인 오류는 message)이고,
  계정 상태 오류에는 hint가 붙는다 (result.py)

테스트: tests/mcp/test_rest_call.py
"""
import json
from collections.abc import Mapping
from enum import Enum
from functools import cache
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

import httpx
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult
from pydantic import TypeAdapter, ValidationError
from starlette.requests import HTTPConnection
from starlette.types import Receive, Scope, Send

from app.core.auth.mcp import MCP_TOOL_SCOPE, MCP_TOOL_USER
from app.core.auth.model import CurrentUser
from app.core.error_handlers import DomainException
from app.mcp.common.bind import BoundTool
from app.mcp.common.dto import unknown_keys
from app.mcp.common.result import output, tool_error, tool_result

# REST 요청에 넘기지 않는 /mcp 요청의 헤더. 사용자는 요청 상태로 넘기고 본문은 새로 만든다
_DROPPED_HEADERS = frozenset({b"authorization", b"content-type", b"content-length", b"transfer-encoding"})

# 경로 자리의 인자 (bind.py가 UUID나 문자열 enum인 경로만 받는다)
_UUID = TypeAdapter(UUID)


@cache
def _enum(values: tuple[str, ...]) -> TypeAdapter:
    """values 중 하나와 같은 문자열만 받는 검증기. 오류는 REST의 enum 경로 인자와 같다"""
    return TypeAdapter(Enum("PathEnum", {value: value for value in values}, type=str))

# /mcp 요청을 받은 앱을 담는 요청 상태의 키
MCP_APP = "mcp_app"


def _text(value: Any) -> str:
    """경로·쿼리에 넣는 인자 값. 문자열은 그대로, 그 밖에는 JSON (true, 1)"""
    return value if isinstance(value, str) else json.dumps(value)


def _request(entry: BoundTool, arguments: dict[str, Any]) -> tuple[str, str, bytes | None]:
    """인자로 만든 REST 요청의 경로, 쿼리 문자열, 본문(JSON). null인 쿼리 인자는 넣지 않는다"""
    names = entry.path_arguments
    body_name = entry.tool.body
    path = entry.path.format(**{name: quote(_text(arguments[name]), safe="") for name in names})
    query = {
        name: [_text(item) for item in value] if isinstance(value, list) else _text(value)
        for name in entry.tool.arguments
        if name not in names and name != body_name and (value := arguments.get(name)) is not None
    }
    body = None
    if body_name and body_name in arguments:
        body = json.dumps(arguments[body_name]).encode()
    return path, urlencode(query, doseq=True), body


async def _send(
        connection: HTTPConnection, user: CurrentUser, entry: BoundTool, arguments: dict[str, Any],
) -> tuple[int, bytes]:
    """도구의 REST 요청을 앱에 넘기고 응답의 상태 코드와 본문을 돌려준다"""
    path, query, body = _request(entry, arguments)
    headers = [(name, value) for name, value in connection.scope["headers"] if name not in _DROPPED_HEADERS]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    headers.append((b"content-length", str(len(body or b"")).encode()))
    app = connection.scope["state"][MCP_APP]

    async def with_user(scope: Scope, receive: Receive, send: Send) -> None:
        scope["state"] = {MCP_TOOL_USER: user, MCP_TOOL_SCOPE: entry.scope}
        await app(scope, receive, send)

    # 처리하지 못한 예외는 오류 처리기가 500 응답을 보낸 뒤 다시 던진다. 그 응답으로 답한다 (예외는 오류 처리기가 기록했다)
    transport = httpx.ASGITransport(with_user, raise_app_exceptions=False, client=connection.scope.get("client"))
    scheme, server = connection.scope.get("scheme", "http"), connection.scope.get("server")
    origin = f"{scheme}://{server[0]}:{server[1]}" if server else str(connection.base_url).rstrip("/")
    # client.send는 클라이언트의 기본 헤더(User-Agent 등)를 더하지 않는다
    async with httpx.AsyncClient(transport=transport) as client:
        request = httpx.Request(entry.method, f"{origin}{path}?{query}", headers=headers, content=body)
        response = await client.send(request)
    return response.status_code, response.content


async def call_tool(
        tools: Mapping[str, BoundTool], name: str, arguments: dict[str, Any] | None, connection: HTTPConnection,
        user: CurrentUser,
) -> CallToolResult:
    """user로 tools의 도구를 실행한다. 모르는 도구는 JSON-RPC 오류(Invalid params)다

    모르는 인자·경로 자리의 인자(UUID·enum)·local 인자 확인 → REST 요청 → 결과 모양. 여기서 틀리면 REST 요청을 만들지 않는다.
    그 밖의 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다.
    모르는 인자는 tools/list에 낸 도구 정의의 inputSchema로 가린다
    """
    entry = tools.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    arguments = arguments or {}
    unknown = unknown_keys(arguments, entry.definition.input_schema)
    if unknown:
        return tool_error(422, [
            {"type": "extra_forbidden", "loc": list(loc), "msg": "Extra inputs are not permitted"} for loc in unknown
        ])
    invalid = []
    for argument in entry.path_arguments:
        if arguments.get(argument) is None:
            invalid.append({"type": "missing", "loc": ["path", argument], "msg": "Field required"})
            continue
        try:
            values = entry.path_enums.get(argument)
            (_enum(values) if values else _UUID).validate_python(arguments[argument])
        except ValidationError as e:
            invalid += [{**error, "loc": ["path", argument]} for error in json.loads(e.json(include_url=False))]
    if invalid:
        return tool_error(422, invalid)
    local_args = None
    local = entry.local
    if local:
        try:
            local_args = local.model_validate({k: arguments[k] for k in local.model_fields if k in arguments})
        except ValidationError as e:
            return tool_error(422, json.loads(e.json(include_url=False)))
    body_input, body_name = entry.tool.body_input, entry.tool.body
    if body_input and isinstance(arguments.get(body_name), dict):
        body, timezone = arguments[body_name], arguments.get("timezone")
        try:
            parsed = body_input.model_validate(body, context={"timezone": timezone})
            filled = parsed.fill(timezone)
        except ValidationError as e:
            return tool_error(422, [
                {**error, "loc": [body_name, *error["loc"]]} for error in json.loads(e.json(include_url=False))
            ])
        except DomainException as e:
            return tool_error(e.status_code, e.detail)
        rest_body = {key: value for key, value in body.items() if key not in body_input.MCP_FIELDS}
        arguments = {**arguments, body_name: {**rest_body, **filled}}

    status_code, content = await _send(connection, user, entry, arguments)
    try:
        data = json.loads(content)
    except ValueError:
        data = content.decode(errors="replace")
    if status_code >= 400:
        detail = data.get("detail", data.get("message")) if isinstance(data, dict) else data
        return tool_error(status_code, detail)
    return tool_result(output(entry, data, local_args))
