"""
MCP 도구 (일정·할 일)

도구는 에이전트에 맞춘 정의(이름, 설명, 인자 모델, 결과 모양)와 그 도구가 부르는 REST 경로(HTTP 메서드, 경로)다.
도구를 부르면 인자를 검증하고, 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과 모양으로 바꾼다.
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py)
- 요청은 /mcp 요청을 받은 앱(요청 상태 MCP_APP, app/mcp/server.py가 넣는다)에 넘긴다
- GET 경로의 도구는 읽기 도구다. 읽기 세션을 받고(app/db/session.py) 도구 목록의 readOnlyHint가 true다.
  그 밖의 도구는 쓰기 도구이고, /mcp가 도구를 실행하기 전에 읽기·쓰기 scope를 확인한다 (app/mcp/server.py)
- 경로의 자리에 넣는 인자는 퍼센트 인코딩해 그 자리 하나에만 들어간다
- 인자 모델로 검증하지 못한 인자는 REST 요청 없이 422 오류다
- REST가 오류로 답하면 isError 결과다. 내용은 REST 응답의 status_code와 detail(도메인 오류는 message)이다
- 목록 도구는 REST의 목록을 limit·offset으로 나눠 준다 (_page)

테스트: tests/mcp/
"""
import json
from typing import Any

import anyio
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent
from pydantic import BaseModel, ValidationError
from starlette.requests import HTTPConnection
from starlette.types import Message

from app.core.auth.mcp import MCP_TOOL_USER
from app.core.auth.model import CurrentUser
from app.mcp.schema.dto import (
    CreateScheduleArgs,
    CreateTodoArgs,
    DeleteScheduleArgs,
    DeleteTodoArgs,
    GetScheduleArgs,
    GetTodoArgs,
    ListSchedulesArgs,
    ListTodosArgs,
    McpTool,
    PageArgs,
    UpdateScheduleArgs,
    UpdateTodoArgs,
)

# REST 요청에 넘기지 않는 /mcp 요청의 헤더. 사용자는 요청 상태로 넘기고 본문은 새로 만든다
_DROPPED_HEADERS = frozenset({b"authorization", b"content-type", b"content-length", b"transfer-encoding"})

# /mcp 요청을 받은 앱을 담는 요청 상태의 키
MCP_APP = "mcp_app"


# ============ 실행 ============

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
        name: str, arguments: dict[str, Any] | None, connection: HTTPConnection, user: CurrentUser,
) -> CallToolResult:
    """user로 도구를 실행한다. 모르는 도구는 JSON-RPC 오류(Invalid params)다

    인자 검증 → REST 요청 → 결과 모양. 인자가 틀리면 REST 요청을 만들지 않는다
    """
    entry = TOOLS.get(name)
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


# ============ 결과 모양 ============

def _page(items: list, args: PageArgs) -> dict:
    """REST의 목록을 limit·offset으로 나눈다"""
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


_PAGE_ARGUMENTS = frozenset(PageArgs.model_fields)


# ============ 도구 ============

TOOLS: dict[str, McpTool] = {entry.name: entry for entry in (
    # 일정 (app/api/v1/schedules.py)
    McpTool(
        name="list_schedules",
        title="List schedules",
        description=(
            "List the user's schedules that overlap a date range. Recurring schedules are expanded into occurrences; "
            "an occurrence has parent_id (the recurring schedule) and instance_start."
        ),
        arguments=ListSchedulesArgs,
        method="GET",
        path="/v1/schedules",
        local=_PAGE_ARGUMENTS,
        result=_page,
    ),
    McpTool(
        name="get_schedule",
        title="Get a schedule",
        description="Get one schedule, or one occurrence of a recurring schedule.",
        arguments=GetScheduleArgs,
        method="GET",
        path="/v1/schedules/{schedule_id}",
    ),
    McpTool(
        name="create_schedule",
        title="Create a schedule",
        description="Create a schedule for the user. Optionally create a todo with it (create_todo_options).",
        arguments=CreateScheduleArgs,
        method="POST",
        path="/v1/schedules",
        body="schedule",
    ),
    McpTool(
        name="update_schedule",
        title="Update a schedule",
        description=(
            "Change fields of one of the user's schedules. With instance_start, only that occurrence of a recurring "
            "schedule changes."
        ),
        arguments=UpdateScheduleArgs,
        method="PATCH",
        path="/v1/schedules/{schedule_id}",
        body="changes",
        destructive=True,
        idempotent=True,
    ),
    McpTool(
        name="delete_schedule",
        title="Delete a schedule",
        description=(
            "Delete one of the user's schedules. With instance_start, only that occurrence of a recurring schedule "
            "is deleted."
        ),
        arguments=DeleteScheduleArgs,
        method="DELETE",
        path="/v1/schedules/{schedule_id}",
        destructive=True,
        idempotent=True,
    ),
    # 할 일 (app/api/v1/todos.py)
    McpTool(
        name="list_todos",
        title="List todos",
        description=(
            "List the user's todos, ordered by status, then deadline, then newest first. "
            "parent_id links a todo to its parent todo."
        ),
        arguments=ListTodosArgs,
        method="GET",
        path="/v1/todos",
        local=_PAGE_ARGUMENTS,
        result=_page,
    ),
    McpTool(
        name="get_todo",
        title="Get a todo",
        description="Get one todo with its deadline schedules.",
        arguments=GetTodoArgs,
        method="GET",
        path="/v1/todos/{todo_id}",
    ),
    McpTool(
        name="create_todo",
        title="Create a todo",
        description="Create a todo for the user.",
        arguments=CreateTodoArgs,
        method="POST",
        path="/v1/todos",
        body="todo",
    ),
    McpTool(
        name="update_todo",
        title="Update a todo",
        description="Change fields of one of the user's todos, for example its status, title or deadline.",
        arguments=UpdateTodoArgs,
        method="PATCH",
        path="/v1/todos/{todo_id}",
        body="changes",
        destructive=True,
        idempotent=True,
    ),
    McpTool(
        name="delete_todo",
        title="Delete a todo",
        description="Delete one of the user's todos.",
        arguments=DeleteTodoArgs,
        method="DELETE",
        path="/v1/todos/{todo_id}",
        destructive=True,
        idempotent=True,
    ),
)}
