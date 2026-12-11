"""
MCP 도구의 정의(McpTool)와 실행(call_tool)

도구는 에이전트에 보이는 이름·설명·인자 설명과, 그 도구가 부르는 REST 경로의 함수, 결과 모양이다.
REST 경로의 HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서 읽는다 (McpTool.bind, 앱마다 한 번).
도구를 부르면 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과 모양으로 바꾼다.
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py)
- 요청은 /mcp 요청을 받은 앱(요청 상태 MCP_APP, app/mcp/server.py가 넣는다)에 넘긴다
- REST 요청은 httpx의 ASGITransport로 앱에 넘긴다. 바깥 요청의 헤더(인증·본문 헤더 빼고)와 클라이언트 주소를 그대로 쓴다
- 경로 자리의 인자는 UUID다. UUID가 아닌 값은 REST 요청 없이 REST와 같은 422 오류(loc ["path", 이름])라
  /나 .. 같은 값이 다른 자리나 다른 경로로 넘어가지 않는다. 경로 자리가 UUID가 아닌 REST 경로는 도구로 내지 않는다
- 인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 경로로 만든 OpenAPI 문서의 그 경로에서 가져온다.
  tools.py에 적은 인자 이름이 그 경로의 인자와 다르면 도구 정의를 만들 때 실패한다
- inputSchema는 모르는 인자를 받지 않는다(맨 위와 본문 인자 안의 속성이 있는 객체에 additionalProperties: false)
- body_input(BodyInput, app/mcp/common/dto.py)은 본문 인자 중 MCP가 해석하는 부분이다 (예: 종일 일정의 all_day).
  그 DTO로 본문을 검증하고, MCP 전용 필드를 빼고, fill()이 돌려준 필드를 채워 REST에 넘긴다.
  검증 오류는 본문 인자 이름 아래 위치의 422, 도메인 예외는 REST처럼 그 status_code와 detail의 오류다
- 모르는 인자가 있거나 경로 자리의 인자가 없거나 UUID가 아니거나 local 인자나 body_input이 틀리면 REST 요청 없이 오류다.
  그 밖의 입력 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다
- REST가 오류로 답하면 isError 결과다. 내용은 REST 응답의 status_code와 detail(도메인 오류는 message)이다

테스트: tests/mcp/test_rest_call.py
"""
import json
import string
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

import httpx
from fastapi.routing import APIRoute, iter_route_contexts
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError
from starlette.requests import HTTPConnection
from starlette.routing import BaseRoute
from starlette.types import Receive, Scope, Send

from app.core.auth.mcp import MCP_TOOL_USER
from app.core.auth.model import CurrentUser
from app.core.base_model import CustomModel
from app.core.error_handlers import DomainException
from app.mcp.common.dto import BodyInput, closed, input_schema, openapi_schema, unknown_keys
from app.mcp.common.service import compact


# ============ 정의 ============


def _compact(data: Any, page: BaseModel | None) -> Any:
    return compact(data)


class McpTool(CustomModel):
    """도구 하나

    route는 부르는 REST 경로의 함수(app/api/v1)다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서 읽는다 (bind).
    arguments는 도구가 받는 REST 인자의 이름과 설명(None이면 설명 없음)이고, 이름은 그 경로의 경로·쿼리 인자와
    body 인자를 빠짐없이 담는다. 인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 가져온다.
    path의 {이름} 자리에는 같은 이름의 인자가, body 인자는 요청 본문에, 그 밖의 인자는 쿼리에 들어간다.
    local은 REST 요청에 넣지 않는 인자의 모델이다. result는 REST의 응답과 local 인자로 도구의 결과를 만든다
    (기본은 compact, app/mcp/common/service.py).
    body_input은 본문 인자 중 MCP가 해석해 REST 본문의 필드를 채우는 DTO다 (BodyInput)
    """
    model_config = ConfigDict(frozen=True)

    name: str
    title: str
    description: str
    arguments: dict[str, str | None]
    route: Callable[..., Any]
    body: str | None = None
    local: type[BaseModel] | None = None
    result: Callable[[Any, Any], Any] = _compact
    body_input: type[BodyInput] | None = None
    destructive: bool = False
    idempotent: bool = False

    def bind(self, routes: Sequence[BaseRoute], openapi: dict) -> "BoundTool":
        """routes(앱의 경로)에서 route가 붙은 메서드·경로를 찾고 openapi(앱의 OpenAPI 문서)로 도구 정의를 만든다

        route가 한 번, 메서드 하나로 붙어 있지 않거나 arguments가 그 경로의 인자와 다르면 ValueError
        """
        mounted = [
            (method, context.path_format) for context in iter_route_contexts(routes)
            if isinstance(context.original_route, APIRoute) and context.original_route.endpoint is self.route
            for method in context.methods
        ]
        if len(mounted) != 1:
            raise ValueError(f"{self.name}: {self.route.__qualname__} must be mounted once with one method: {mounted}")
        method, path = mounted[0]
        writes = method != "GET"
        hints = {"destructive_hint": self.destructive, "idempotent_hint": self.idempotent} if writes else {}
        definition = Tool(
            name=self.name,
            title=self.title,
            description=self.description,
            input_schema=self._input_schema(openapi, method, path),
            annotations=ToolAnnotations(title=self.title, read_only_hint=not writes, open_world_hint=False, **hints),
        )
        return BoundTool(tool=self, method=method, path=path, definition=definition)

    def _input_schema(self, openapi: dict, method: str, path: str) -> dict:
        """openapi의 method·path로 만든 inputSchema. arguments가 그 경로의 인자와 다르면 ValueError"""
        operation = openapi["paths"].get(path, {}).get(method.lower())
        if operation is None:
            raise ValueError(f"{self.name}: {method} {path} is not in the OpenAPI document")
        parameters = {p["name"]: p for p in operation.get("parameters", []) if p["in"] in ("path", "query")}
        not_uuid = [
            name for name, p in parameters.items()
            if p["in"] == "path" and (p["schema"].get("type"), p["schema"].get("format")) != ("string", "uuid")
        ]
        if not_uuid:
            raise ValueError(f"{self.name}: path parameters {not_uuid} of {method} {path} are not UUIDs")
        request_body = operation.get("requestBody")
        expected = {*parameters, *([self.body] if self.body else [])}
        local = self.local.model_fields if self.local else {}
        if (request_body is None) != (self.body is None) or set(self.arguments) != expected or set(local) & expected:
            raise ValueError(
                f"{self.name}: arguments {sorted(self.arguments)} (body {self.body!r}, local {sorted(local)}) "
                f"do not match {method} {path}: parameters {sorted(parameters)}, "
                f"request body {request_body is not None}"
            )

        schema = closed(input_schema(self.local)) if self.local else {"type": "object", "properties": {}}
        required = schema.pop("required", [])
        for name, description in self.arguments.items():
            if name == self.body:
                source, is_required = request_body["content"]["application/json"], request_body.get("required", False)
            else:
                source, is_required = parameters[name], parameters[name].get("required", False)
            schema["properties"][name] = openapi_schema(source["schema"], openapi)
            if name == self.body:
                closed(schema["properties"][name])
                body_schema = schema["properties"][name]
                if self.body_input:
                    added = input_schema(self.body_input)["properties"]
                    body_schema["properties"].update(
                        {field: closed(added[field]) for field in self.body_input.MCP_FIELDS}
                    )
                fills = self.body_input.FILLS if self.body_input else ()
                body_required = [field for field in body_schema.get("required", []) if field not in fills]
                if body_required:
                    body_schema["required"] = body_required
                else:
                    body_schema.pop("required", None)
            if description is not None:
                schema["properties"][name]["description"] = description
            if is_required:
                required.append(name)
        if required:
            schema["required"] = required
        schema["additionalProperties"] = False
        return schema


class BoundTool(CustomModel):
    """앱에 맞춘 도구 (McpTool.bind). 앱의 경로에서 읽은 REST 메서드·경로와 tools/list에 내는 도구 정의다"""
    model_config = ConfigDict(frozen=True)

    tool: McpTool
    method: str
    path: str
    definition: Tool

    @property
    def writes(self) -> bool:
        """GET이 아닌 경로의 도구는 쓰기 도구다"""
        return self.method != "GET"

    @property
    def path_arguments(self) -> list[str]:
        """path의 {이름} 자리에 들어가는 인자"""
        return [field for _, field, _, _ in string.Formatter().parse(self.path) if field]

    def request(self, arguments: dict[str, Any]) -> tuple[str, str, bytes | None]:
        """인자로 만든 REST 요청의 경로, 쿼리 문자열, 본문(JSON). null인 쿼리 인자는 넣지 않는다"""
        names = self.path_arguments
        body_name = self.tool.body
        path = self.path.format(**{name: quote(_text(arguments[name]), safe="") for name in names})
        query = {
            name: [_text(item) for item in value] if isinstance(value, list) else _text(value)
            for name in self.tool.arguments
            if name not in names and name != body_name and (value := arguments.get(name)) is not None
        }
        body = None
        if body_name and body_name in arguments:
            body = json.dumps(arguments[body_name]).encode()
        return path, urlencode(query, doseq=True), body


def _text(value: Any) -> str:
    """경로·쿼리에 넣는 인자 값. 문자열은 그대로, 그 밖에는 JSON (true, 1)"""
    return value if isinstance(value, str) else json.dumps(value)


# ============ 실행 ============

# REST 요청에 넘기지 않는 /mcp 요청의 헤더. 사용자는 요청 상태로 넘기고 본문은 새로 만든다
_DROPPED_HEADERS = frozenset({b"authorization", b"content-type", b"content-length", b"transfer-encoding"})

# 경로 자리의 인자 (McpTool.input_schema가 UUID만 받는다)
_UUID = TypeAdapter(UUID)

# /mcp 요청을 받은 앱을 담는 요청 상태의 키
MCP_APP = "mcp_app"


def _result(data: Any) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


def _error(status_code: int, detail: Any) -> CallToolResult:
    data = {"status_code": status_code, "detail": detail}
    return CallToolResult(content=[TextContent(text=json.dumps(data, ensure_ascii=False))], is_error=True)


async def _send(
        connection: HTTPConnection, user: CurrentUser, entry: BoundTool, arguments: dict[str, Any],
) -> tuple[int, bytes]:
    """도구의 REST 요청을 앱에 넘기고 응답의 상태 코드와 본문을 돌려준다"""
    path, query, body = entry.request(arguments)
    headers = [(name, value) for name, value in connection.scope["headers"] if name not in _DROPPED_HEADERS]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    headers.append((b"content-length", str(len(body or b"")).encode()))
    app = connection.scope["state"][MCP_APP]

    async def with_user(scope: Scope, receive: Receive, send: Send) -> None:
        scope["state"] = {MCP_TOOL_USER: user}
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

    모르는 인자·경로 자리의 인자(UUID)·local 인자 확인 → REST 요청 → 결과 모양. 여기서 틀리면 REST 요청을 만들지 않는다.
    그 밖의 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다.
    모르는 인자는 tools/list에 낸 도구 정의의 inputSchema로 가린다
    """
    entry = tools.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    arguments = arguments or {}
    unknown = unknown_keys(arguments, entry.definition.input_schema)
    if unknown:
        return _error(422, [
            {"type": "extra_forbidden", "loc": list(loc), "msg": "Extra inputs are not permitted"} for loc in unknown
        ])
    invalid = []
    for argument in entry.path_arguments:
        if arguments.get(argument) is None:
            invalid.append({"type": "missing", "loc": [argument], "msg": "Field required"})
            continue
        try:
            _UUID.validate_python(arguments[argument])
        except ValidationError as e:
            invalid += [{**error, "loc": ["path", argument]} for error in json.loads(e.json(include_url=False))]
    if invalid:
        return _error(422, invalid)
    page = None
    local = entry.tool.local
    if local:
        try:
            page = local.model_validate({k: arguments[k] for k in local.model_fields if k in arguments})
        except ValidationError as e:
            return _error(422, json.loads(e.json(include_url=False)))
    body_input, body_name = entry.tool.body_input, entry.tool.body
    if body_input and isinstance(arguments.get(body_name), dict):
        body, timezone = arguments[body_name], arguments.get("timezone")
        try:
            parsed = body_input.model_validate(body, context={"timezone": timezone})
            filled = parsed.fill(timezone)
        except ValidationError as e:
            return _error(422, [
                {**error, "loc": [body_name, *error["loc"]]} for error in json.loads(e.json(include_url=False))
            ])
        except DomainException as e:
            return _error(e.status_code, e.detail)
        rest_body = {key: value for key, value in body.items() if key not in body_input.MCP_FIELDS}
        arguments = {**arguments, body_name: {**rest_body, **filled}}

    status_code, content = await _send(connection, user, entry, arguments)
    try:
        data = json.loads(content)
    except ValueError:
        data = content.decode(errors="replace")
    if status_code >= 400:
        detail = data.get("detail", data.get("message")) if isinstance(data, dict) else data
        return _error(status_code, detail)
    return _result(entry.tool.result(data, page))
