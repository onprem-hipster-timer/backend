"""
MCP 도구의 정의(McpTool)와 실행(call_tool)

도구는 에이전트에 보이는 이름·설명·인자 설명과, 그 도구가 부르는 REST 경로(HTTP 메서드, 경로), 결과 모양이다.
도구를 부르면 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과 모양으로 바꾼다.
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py)
- 요청은 /mcp 요청을 받은 앱(요청 상태 MCP_APP, app/mcp/server.py가 넣는다)에 넘긴다
- 경로의 자리에 넣는 인자는 퍼센트 인코딩해 그 자리 하나에만 들어간다
- 인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서(app.openapi())의 그 경로에서 가져온다.
  tools.py에 적은 인자 이름이 그 경로의 인자와 다르면 도구 정의를 만들 때 실패한다
- inputSchema는 모르는 인자를 받지 않는다(맨 위와 본문 인자 안의 속성이 있는 객체에 additionalProperties: false)
- 모르는 인자가 있거나 경로 자리의 인자가 없거나 local 인자가 틀리면 REST 요청 없이 422 오류다.
  그 밖의 입력 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다
- REST가 오류로 답하면 isError 결과다. 내용은 REST 응답의 status_code와 detail(도메인 오류는 message)이다

테스트: tests/mcp/test_rest_call.py
"""
import json
import string
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote, urlencode

import anyio
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, ConfigDict, ValidationError
from starlette.requests import HTTPConnection
from starlette.types import Message

from app.core.auth.mcp import MCP_TOOL_USER
from app.core.auth.model import CurrentUser
from app.core.base_model import CustomModel
from app.mcp.common.dto import closed, input_schema, openapi_schema, unknown_keys


# ============ 정의 ============

def _same(data: Any, page: BaseModel | None) -> Any:
    return data


class McpTool(CustomModel):
    """도구 하나

    method·path는 부르는 REST 경로다. arguments는 도구가 받는 REST 인자의 이름과 설명(None이면 설명 없음)이고,
    이름은 그 경로의 경로·쿼리 인자와 body 인자를 빠짐없이 담는다. 인자의 타입·기본값·필수 여부와 본문 스키마는
    앱의 OpenAPI 문서에서 가져온다. path의 {이름} 자리에는 같은 이름의 인자가, body 인자는 요청 본문에,
    그 밖의 인자는 쿼리에 들어간다. local은 REST 요청에 넣지 않는 인자의 모델이다.
    result는 REST의 응답과 local 인자로 도구의 결과를 만든다
    """
    model_config = ConfigDict(frozen=True)

    name: str
    title: str
    description: str
    arguments: dict[str, str | None]
    method: str
    path: str
    body: str | None = None
    local: type[BaseModel] | None = None
    result: Callable[[Any, Any], Any] = _same
    destructive: bool = False
    idempotent: bool = False

    @property
    def writes(self) -> bool:
        """GET이 아닌 경로의 도구는 쓰기 도구다"""
        return self.method != "GET"

    @property
    def path_arguments(self) -> list[str]:
        """path의 {이름} 자리에 들어가는 인자"""
        return [field for _, field, _, _ in string.Formatter().parse(self.path) if field]

    def input_schema(self, openapi: dict) -> dict:
        """openapi(앱의 OpenAPI 문서)의 REST 경로로 만든 inputSchema. arguments가 그 경로의 인자와 다르면 ValueError"""
        operation = openapi["paths"].get(self.path, {}).get(self.method.lower())
        if operation is None:
            raise ValueError(f"{self.name}: {self.method} {self.path} is not in the OpenAPI document")
        parameters = {p["name"]: p for p in operation.get("parameters", []) if p["in"] in ("path", "query")}
        request_body = operation.get("requestBody")
        expected = {*parameters, *([self.body] if self.body else [])}
        local = self.local.model_fields if self.local else {}
        if (request_body is None) != (self.body is None) or set(self.arguments) != expected or set(local) & expected:
            raise ValueError(
                f"{self.name}: arguments {sorted(self.arguments)} (body {self.body!r}, local {sorted(local)}) "
                f"do not match {self.method} {self.path}: parameters {sorted(parameters)}, "
                f"request body {request_body is not None}"
            )

        schema = input_schema(self.local) if self.local else {"type": "object", "properties": {}}
        required = schema.pop("required", [])
        for name, description in self.arguments.items():
            if name == self.body:
                source, is_required = request_body["content"]["application/json"], request_body.get("required", False)
            else:
                source, is_required = parameters[name], parameters[name].get("required", False)
            schema["properties"][name] = openapi_schema(source["schema"], openapi)
            if name == self.body:
                closed(schema["properties"][name])
            if description is not None:
                schema["properties"][name]["description"] = description
            if is_required:
                required.append(name)
        if required:
            schema["required"] = required
        schema["additionalProperties"] = False
        return schema

    def definition(self, openapi: dict) -> Tool:
        """tools/list에 내는 도구 정의"""
        hints = {"destructive_hint": self.destructive, "idempotent_hint": self.idempotent} if self.writes else {}
        return Tool(
            name=self.name,
            title=self.title,
            description=self.description,
            input_schema=self.input_schema(openapi),
            annotations=ToolAnnotations(
                title=self.title, read_only_hint=not self.writes, open_world_hint=False, **hints,
            ),
        )

    def request(self, arguments: dict[str, Any]) -> tuple[str, str, bytes | None]:
        """인자로 만든 REST 요청의 경로, 쿼리 문자열, 본문(JSON). null인 쿼리 인자는 넣지 않는다"""
        names = self.path_arguments
        path = self.path.format(**{name: quote(_text(arguments[name]), safe="") for name in names})
        query = {
            name: [_text(item) for item in value] if isinstance(value, list) else _text(value)
            for name in self.arguments
            if name not in names and name != self.body and (value := arguments.get(name)) is not None
        }
        body = None
        if self.body and self.body in arguments:
            body = json.dumps(arguments[self.body]).encode()
        return path, urlencode(query, doseq=True), body


def _text(value: Any) -> str:
    """경로·쿼리에 넣는 인자 값. 문자열은 그대로, 그 밖에는 JSON (true, 1)"""
    return value if isinstance(value, str) else json.dumps(value)


# ============ 실행 ============

# REST 요청에 넘기지 않는 /mcp 요청의 헤더. 사용자는 요청 상태로 넘기고 본문은 새로 만든다
_DROPPED_HEADERS = frozenset({b"authorization", b"content-type", b"content-length", b"transfer-encoding"})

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
        connection: HTTPConnection, user: CurrentUser, entry: McpTool, arguments: dict[str, Any],
) -> tuple[int, bytes]:
    """도구의 REST 요청을 앱에 넘기고 응답의 상태 코드와 본문을 돌려준다"""
    path, query, body = entry.request(arguments)
    headers = [(name, value) for name, value in connection.scope["headers"] if name not in _DROPPED_HEADERS]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    headers.append((b"content-length", str(len(body or b"")).encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": connection.scope.get("http_version", "1.1"),
        "method": entry.method,
        "scheme": connection.scope.get("scheme", "http"),
        "server": connection.scope.get("server"),
        "client": connection.scope.get("client"),
        "root_path": "",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "headers": headers,
        "state": {MCP_TOOL_USER: user},
    }
    received = False

    async def receive() -> Message:
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": body or b"", "more_body": False}
        # 본문 뒤로는 연결이 열려 있는 것처럼 기다린다
        await anyio.sleep_forever()

    start: dict = {}
    chunks: list[bytes] = []

    async def send(message: Message) -> None:
        if message["type"] == "http.response.start":
            start.update(message)
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))

    try:
        await connection.scope["state"][MCP_APP](scope, receive, send)
    except Exception:
        # 오류 처리기가 500 응답을 보낸 뒤 다시 던진 예외다. 그 응답으로 답한다 (예외는 오류 처리기가 기록했다)
        if not start:
            raise
    return start["status"], b"".join(chunks)


async def call_tool(
        tools: Mapping[str, McpTool], name: str, arguments: dict[str, Any] | None, connection: HTTPConnection,
        user: CurrentUser,
) -> CallToolResult:
    """user로 tools의 도구를 실행한다. 모르는 도구는 JSON-RPC 오류(Invalid params)다

    모르는 인자·경로 자리의 인자·local 인자 확인 → REST 요청 → 결과 모양. 여기서 틀리면 REST 요청을 만들지 않는다.
    그 밖의 검증(타입, 형식, 쿼리·본문의 필수 인자, 도메인 규칙)은 REST 경로가 한다
    """
    entry = tools.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    arguments = arguments or {}
    unknown = unknown_keys(arguments, entry.input_schema(connection.scope["state"][MCP_APP].openapi()))
    if unknown:
        return _error(422, [
            {"type": "extra_forbidden", "loc": list(loc), "msg": "Extra inputs are not permitted"} for loc in unknown
        ])
    missing = [
        {"type": "missing", "loc": [argument], "msg": "Field required"}
        for argument in entry.path_arguments if arguments.get(argument) is None
    ]
    if missing:
        return _error(422, missing)
    page = None
    if entry.local:
        try:
            page = entry.local.model_validate({k: arguments[k] for k in entry.local.model_fields if k in arguments})
        except ValidationError as e:
            return _error(422, json.loads(e.json(include_url=False)))

    status_code, content = await _send(connection, user, entry, arguments)
    try:
        data = json.loads(content)
    except ValueError:
        data = content.decode(errors="replace")
    if status_code >= 400:
        detail = data.get("detail", data.get("message")) if isinstance(data, dict) else data
        return _error(status_code, detail)
    return _result(entry.result(data, page))
