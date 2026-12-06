"""
MCP 도구 (일정·할 일)

도구는 에이전트에 맞춘 정의(이름, 설명, 인자 모델, 결과 모양)와 그 도구가 부르는 REST 경로(HTTP 메서드, 경로)다.
도구를 부르면 인자를 검증하고, 인자로 REST 요청을 만들어 앱(ASGI)에 넘기고, REST의 응답을 도구의 결과 모양으로 바꾼다.
인증, 계정 확인, 세션, 쓰기 scope 확인, 입력 검증, 예외 처리, 요청 한도는 REST 경로의 것 그대로다.

- 요청의 사용자는 /mcp에서 검증한 사용자다. 토큰은 넘기지 않고 요청 상태(MCP_TOOL_USER)로 넘긴다 (app/core/auth/mcp.py)
- GET 경로의 도구는 읽기 도구다. 읽기 세션을 받고(app/db/session.py) 도구 목록의 readOnlyHint가 true다.
  그 밖의 도구는 쓰기 도구이고, /mcp가 도구를 실행하기 전에 읽기·쓰기 scope를 확인한다 (app/mcp/server.py)
- 경로의 자리에 넣는 인자는 퍼센트 인코딩해 그 자리 하나에만 들어간다
- 인자 모델로 검증하지 못한 인자는 REST 요청 없이 422 오류다
- REST가 오류로 답하면 isError 결과다. 내용은 REST 응답의 status_code와 detail(도메인 오류는 message)이다
- 목록 도구는 REST의 목록을 limit·offset으로 나눠 준다 (_page)

테스트: tests/mcp/
"""
import json
import string
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

import anyio
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, Field, ValidationError
from starlette.requests import HTTPConnection
from starlette.types import Message

from app.core.auth.mcp import MCP_TOOL_USER
from app.core.constants import ResourceScope
from app.domain.schedule.enums import SourceTodoPolicy
from app.domain.schedule.schema.dto import ScheduleCreate, ScheduleUpdate
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy
from app.domain.todo.schema.dto import TodoCreate, TodoUpdate

# 목록 도구 한 번의 응답에 담는 최대 개수. 응답 크기를 클라이언트의 컨텍스트에 맞게 묶는다
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 200

# REST 요청에 넘기지 않는 /mcp 요청의 헤더. 사용자는 요청 상태로 넘기고 본문은 새로 만든다
_DROPPED_HEADERS = frozenset({b"authorization", b"content-type", b"content-length", b"transfer-encoding"})


# ============ 도구 정의 ============

def _same(data: Any, args: BaseModel) -> Any:
    return data


@dataclass(frozen=True)
class McpTool:
    """도구 하나

    method·path는 부르는 REST 경로다. path의 {이름} 자리에는 같은 이름의 인자가, body 인자는 요청 본문에,
    그 밖의 인자는 쿼리에 들어간다 (local 인자는 넣지 않는다). result는 REST의 응답을 도구의 결과로 바꾼다
    """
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


def input_schema(model: type[BaseModel]) -> dict:
    """인자 모델의 JSON Schema. $ref를 풀어 넣고 모델 이름(title)과 DTO 설명을 뺀다

    2025-11-25까지의 클라이언트는 inputSchema의 type·properties·required만 읽는다. 속성의 설명(Field(description=...))은 남긴다
    """
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def inline(node: Any, *, keywords: bool = True) -> Any:
        if isinstance(node, list):
            return [inline(item) for item in node]
        if not isinstance(node, dict):
            return node
        if keywords and "$ref" in node:
            target = {k: v for k, v in defs[node["$ref"].removeprefix("#/$defs/")].items() if k != "description"}
            node = {**target, **{k: v for k, v in node.items() if k != "$ref"}}
        result = {}
        for key, value in node.items():
            if keywords and key == "title":
                continue
            # properties 아래의 키는 속성 이름이다 (이름이 title인 속성도 있다)
            result[key] = inline(value, keywords=not (keywords and key == "properties"))
        return result

    schema.pop("description", None)
    return inline(schema)


# ============ 실행 ============

def _result(data: Any) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


def _error(status_code: int, detail: Any) -> CallToolResult:
    data = {"status_code": status_code, "detail": detail}
    return CallToolResult(content=[TextContent(text=json.dumps(data, ensure_ascii=False))], is_error=True)


async def _send(connection: HTTPConnection, entry: McpTool, args: BaseModel) -> tuple[int, bytes]:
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
        "state": {MCP_TOOL_USER: connection.state.mcp_user},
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
        await connection.app(scope, receive, send)
    except Exception:
        # 오류 처리기가 500 응답을 보낸 뒤 다시 던진 예외다. 그 응답으로 답한다 (예외는 오류 처리기가 기록했다)
        if not start:
            raise
    return start["status"], b"".join(chunks)


async def call_tool(name: str, arguments: dict[str, Any] | None, connection: HTTPConnection) -> CallToolResult:
    """도구를 실행한다. 모르는 도구는 JSON-RPC 오류(Invalid params)다

    인자 검증 → REST 요청 → 결과 모양. 인자가 틀리면 REST 요청을 만들지 않는다
    """
    entry = TOOLS.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    try:
        args = entry.arguments.model_validate(arguments or {})
    except ValidationError as e:
        return _error(422, json.loads(e.json(include_url=False)))

    status_code, content = await _send(connection, entry, args)
    try:
        data = json.loads(content)
    except ValueError:
        data = content.decode(errors="replace")
    if status_code >= 400:
        detail = data.get("detail", data.get("message")) if isinstance(data, dict) else data
        return _error(status_code, detail)
    return _result(entry.result(data, args))


# ============ 인자 ============

class _Timezone(BaseModel):
    timezone: str | None = Field(
        None,
        description="Timezone for the times in the result, e.g. UTC, +09:00, Asia/Seoul. UTC when omitted.",
    )


class _Page(BaseModel):
    limit: int = Field(PAGE_LIMIT_DEFAULT, ge=1, le=PAGE_LIMIT_MAX, description="Maximum number of items to return.")
    offset: int = Field(0, ge=0, description="Number of items to skip. Use next_offset from the previous result.")


_SCOPE_DESCRIPTION = "mine: the user's own items. shared: items other users shared with the user. all: both."
_INSTANCE_START_DESCRIPTION = (
    "For one occurrence of a recurring schedule: its instance_start from list_schedules, "
    "with schedule_id set to the occurrence's parent_id."
)


class ListSchedulesArgs(_Timezone, _Page):
    start_date: datetime = Field(description="Start of the range (ISO 8601).")
    end_date: datetime = Field(description="End of the range (ISO 8601).")
    scope: ResourceScope = Field(ResourceScope.MINE, description=_SCOPE_DESCRIPTION)
    tag_ids: list[UUID] | None = Field(None, description="Only schedules that have all of these tags.")
    group_ids: list[UUID] | None = Field(None, description="Only schedules that have a tag in one of these tag groups.")


class GetScheduleArgs(_Timezone):
    schedule_id: UUID
    instance_start: datetime | None = Field(None, description=_INSTANCE_START_DESCRIPTION)


class CreateScheduleArgs(_Timezone):
    schedule: ScheduleCreate = Field(
        description=(
            "The new schedule. Times are ISO 8601; a time without an offset is UTC. "
            "recurrence_rule is an RFC 5545 RRULE without the 'RRULE:' prefix, e.g. FREQ=WEEKLY;BYDAY=MO."
        ),
    )


class UpdateScheduleArgs(_Timezone):
    schedule_id: UUID
    instance_start: datetime | None = Field(None, description=_INSTANCE_START_DESCRIPTION)
    changes: ScheduleUpdate = Field(description="Only the fields to change. null clears a field.")


class DeleteScheduleArgs(BaseModel):
    schedule_id: UUID
    instance_start: datetime | None = Field(None, description=_INSTANCE_START_DESCRIPTION)
    source_todo_policy: SourceTodoPolicy | None = Field(
        None,
        description=(
            "Required when the schedule is the deadline of a todo (source_todo_id is set): "
            "clear_deadline removes the todo's deadline, keep_deadline keeps it."
        ),
    )
    linked_timer_policy: LinkedTimerPolicy | None = Field(
        None,
        description="Required when timers are linked to the schedule: delete them or unlink them.",
    )


class ListTodosArgs(_Timezone, _Page):
    scope: ResourceScope = Field(ResourceScope.MINE, description=_SCOPE_DESCRIPTION)
    tag_ids: list[UUID] | None = Field(None, description="Only todos that have all of these tags (and their ancestors).")
    todo_group_ids: list[UUID] | None = Field(None, description="Only todos in these todo groups.")


class GetTodoArgs(_Timezone):
    todo_id: UUID


class CreateTodoArgs(_Timezone):
    todo: TodoCreate = Field(
        description=(
            "The new todo. Without todo_group_id it goes to the default group. "
            "A deadline (ISO 8601, UTC without an offset) also creates a schedule at that time."
        ),
    )


class UpdateTodoArgs(_Timezone):
    todo_id: UUID
    changes: TodoUpdate = Field(
        description=(
            "Only the fields to change. Set status to DONE to complete the todo. "
            "deadline: null removes the deadline and needs linked_schedule_policy when the todo has a deadline schedule."
        ),
    )


class DeleteTodoArgs(BaseModel):
    todo_id: UUID
    linked_schedule_policy: LinkedSchedulePolicy | None = Field(
        None,
        description="Required when the todo has a deadline schedule: delete it or unlink it.",
    )
    linked_timer_policy: LinkedTimerPolicy | None = Field(
        None,
        description="Required when timers are linked to the todo: delete them or unlink them.",
    )


# ============ 결과 모양 ============

def _page(items: list, args: _Page) -> dict:
    """REST의 목록을 limit·offset으로 나눈다"""
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


_PAGE_ARGUMENTS = frozenset(_Page.model_fields)


# ============ 도구 ============

TOOLS: dict[str, McpTool] = {entry.name: entry for entry in (
    # 일정 (app/api/v1/schedules.py)
    McpTool(
        "list_schedules",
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
        "get_schedule",
        title="Get a schedule",
        description="Get one schedule, or one occurrence of a recurring schedule.",
        arguments=GetScheduleArgs,
        method="GET",
        path="/v1/schedules/{schedule_id}",
    ),
    McpTool(
        "create_schedule",
        title="Create a schedule",
        description="Create a schedule for the user. Optionally create a todo with it (create_todo_options).",
        arguments=CreateScheduleArgs,
        method="POST",
        path="/v1/schedules",
        body="schedule",
    ),
    McpTool(
        "update_schedule",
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
        "delete_schedule",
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
        "list_todos",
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
        "get_todo",
        title="Get a todo",
        description="Get one todo with its deadline schedules.",
        arguments=GetTodoArgs,
        method="GET",
        path="/v1/todos/{todo_id}",
    ),
    McpTool(
        "create_todo",
        title="Create a todo",
        description="Create a todo for the user.",
        arguments=CreateTodoArgs,
        method="POST",
        path="/v1/todos",
        body="todo",
    ),
    McpTool(
        "update_todo",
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
        "delete_todo",
        title="Delete a todo",
        description="Delete one of the user's todos.",
        arguments=DeleteTodoArgs,
        method="DELETE",
        path="/v1/todos/{todo_id}",
        destructive=True,
        idempotent=True,
    ),
)}
