"""
MCP 도구의 정의(McpTool)와 실행(call_tool)

도구는 에이전트에 보이는 이름·설명·인자 모델과, 그 도구가 부르는 REST 경로(HTTP 메서드, 경로), 결과 모양이다.
도구를 부르면 인자를 검증하고, 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과 모양으로 바꾼다.
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py)
- 요청은 /mcp 요청을 받은 앱(요청 상태 MCP_APP, app/mcp/server.py가 넣는다)에 넘긴다
- 경로의 자리에 넣는 인자는 퍼센트 인코딩해 그 자리 하나에만 들어간다
- 인자 모델로 검증하지 못한 인자는 REST 요청 없이 422 오류다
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
from app.mcp.common.dto import input_schema


# ============ 정의 ============

def _same(data: Any, args: BaseModel) -> Any:
    return data


class McpTool(CustomModel):
    """도구 하나

    method·path는 부르는 REST 경로다. path의 {이름} 자리에는 같은 이름의 인자가, body 인자는 요청 본문에,
    그 밖의 인자는 쿼리에 들어간다 (local 인자는 넣지 않는다). result는 REST의 응답을 도구의 결과로 바꾼다
    """
    model_config = ConfigDict(frozen=True)

    name: str
    title: str
    description: str
    arguments: type[BaseModel]
    method: str
    path: str
    body: str | None = None
    local: frozenset[str] = frozenset()
    result: Callable[[Any, Any], Any] = _same
    destructive: bool = False
    idempotent: bool = False

    @property
    def writes(self) -> bool:
        """GET이 아닌 경로의 도구는 쓰기 도구다"""
        return self.method != "GET"

    def definition(self) -> Tool:
        """tools/list에 내는 도구 정의"""
        hints = {"destructive_hint": self.destructive, "idempotent_hint": self.idempotent} if self.writes else {}
        return Tool(
            name=self.name,
            title=self.title,
            description=self.description,
            input_schema=input_schema(self.arguments),
            annotations=ToolAnnotations(
                title=self.title, read_only_hint=not self.writes, open_world_hint=False, **hints,
            ),
        )

    def request(self, args: BaseModel) -> tuple[str, str, bytes | None]:
        """인자로 만든 REST 요청의 경로, 쿼리 문자열, 본문(JSON)"""
        names = [field for _, field, _, _ in string.Formatter().parse(self.path) if field]
        path = self.path.format(**{name: quote(str(getattr(args, name)), safe="") for name in names})
        excluded = {*names, *self.local, *([self.body] if self.body else [])}
        query = args.model_dump(mode="json", exclude=excluded, exclude_none=True)
        body = None
        if self.body:
            body = json.dumps(getattr(args, self.body).model_dump(mode="json", exclude_unset=True)).encode()
        return path, urlencode(query, doseq=True), body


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


async def _send(connection: HTTPConnection, user: CurrentUser, entry: McpTool, args: BaseModel) -> tuple[int, bytes]:
    """도구의 REST 요청을 앱에 넘기고 응답의 상태 코드와 본문을 돌려준다"""
    path, query, body = entry.request(args)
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

    인자 검증 → REST 요청 → 결과 모양. 인자가 틀리면 REST 요청을 만들지 않는다
    """
    entry = tools.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    try:
        args = entry.arguments.model_validate(arguments or {})
    except ValidationError as e:
        return _error(422, json.loads(e.json(include_url=False)))

    status_code, content = await _send(connection, user, entry, args)
    try:
        data = json.loads(content)
    except ValueError:
        data = content.decode(errors="replace")
    if status_code >= 400:
        detail = data.get("detail", data.get("message")) if isinstance(data, dict) else data
        return _error(status_code, detail)
    return _result(entry.result(data, args))
