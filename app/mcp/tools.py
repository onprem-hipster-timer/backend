"""
MCP 도구 (일정·할 일)

도구마다 받는 세션을 하나 선언한다. read_session을 받는 도구는 읽기 도구, write_session을 받는 도구는 쓰기 도구다.
쓰기 도구인지는 이 선언 하나로 정해지고, 거기서 다음이 나온다.

- write_session은 REST의 쓰기 세션(get_db_transactional)과 같다. 열기 전에 require_write_permission이 쓰기 scope를 확인한다
- /mcp 경로는 쓰기 도구를 부르는 요청이면 도구를 실행하기 전에 읽기·쓰기 scope를 확인한다 (app/mcp/server.py)
- 도구 목록의 readOnlyHint

도구는 REST 경로와 같은 서비스를 같은 순서로 부르고, 입력과 출력은 REST의 DTO 그대로다.
권한이 없는 리소스는 없는 리소스와 같은 오류다 (서비스의 판정 그대로).

도구를 실행하기 전에 읽기 세션으로 계정을 확인한다. REST(get_current_user_synced)와 같이 파기한 계정, 탈퇴를 신청한 계정,
CONSENT_ENFORCED일 때 현재 약관에 동의하지 않은 계정은 거절한다. 표시 프로필 동기화는 하지 않는다.

도구의 오류(입력 검증, 서비스 예외)는 isError 결과로 돌려준다. 내용은 REST 오류 응답의 status_code와 detail이다.

테스트: tests/mcp/
"""
import json
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from mcp.shared.exceptions import MCPError
from mcp_types import INVALID_PARAMS, CallToolResult, TextContent, Tool, ToolAnnotations
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session
from starlette.requests import HTTPConnection

import app.core.config as app_config
from app.core.auth.model import CurrentUser
from app.core.constants import ResourceScope
from app.core.error_handlers import DomainException
from app.db.session import get_db, get_db_transactional, require_write_permission
from app.domain.dateutil.service import parse_timezone
from app.domain.schedule.enums import SourceTodoPolicy
from app.domain.schedule.schema.dto import ScheduleCreate, ScheduleRead, ScheduleUpdate
from app.domain.schedule.service import ScheduleService
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy
from app.domain.todo.schema.dto import TodoCreate, TodoIncludeReason, TodoRead, TodoUpdate
from app.domain.todo.service import TodoService

# 목록 도구 한 번의 응답에 담는 최대 개수. 응답 크기를 클라이언트의 컨텍스트에 맞게 묶는다
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 200


# ============ 세션 ============

@asynccontextmanager
async def read_session(connection: HTTPConnection) -> AsyncIterator[Session]:
    """읽기 세션. REST의 get_db와 같다 (PostgreSQL에서는 READ ONLY 트랜잭션, 끝나면 rollback)"""
    with contextmanager(get_db)() as session:
        yield session


@asynccontextmanager
async def write_session(connection: HTTPConnection) -> AsyncIterator[Session]:
    """쓰기 세션. REST의 get_db_transactional과 같다

    열기 전에 require_write_permission(쓰기 scope)을 거치고, 끝나면 도메인 이벤트를 처리한 뒤 커밋한다. 예외가 나면 rollback
    """
    await require_write_permission(connection)
    with contextmanager(get_db_transactional)(None) as session:
        yield session


SessionFactory = Callable[[HTTPConnection], Any]


# ============ 도구 등록 ============

@dataclass(frozen=True)
class McpTool:
    """도구 하나. session이 write_session이면 쓰기 도구다"""
    name: str
    title: str
    description: str
    arguments: type[BaseModel]
    session: SessionFactory
    run: Callable[[Session, CurrentUser, Any], Any]
    destructive: bool = False
    idempotent: bool = False

    @property
    def writes(self) -> bool:
        return self.session is write_session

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


TOOLS: dict[str, McpTool] = {}


def tool(
        name: str,
        *,
        title: str,
        description: str,
        arguments: type[BaseModel],
        session: SessionFactory,
        destructive: bool = False,
        idempotent: bool = False,
):
    """도구를 TOOLS에 등록한다. session에는 read_session이나 write_session만 준다"""
    if session not in (read_session, write_session):
        raise ValueError(f"{name}: session은 read_session이나 write_session이다")

    def register(run):
        if name in TOOLS:
            raise ValueError(f"{name}: 같은 이름의 도구가 있다")
        TOOLS[name] = McpTool(name, title, description, arguments, session, run, destructive, idempotent)
        return run

    return register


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

def ensure_account_usable(session: Session, sub: str) -> None:
    """REST의 get_current_user_synced와 같은 계정 확인. 쓰지 않는다"""
    from app.domain.consent.exceptions import ConsentRequiredError
    from app.domain.consent.service import consent_pending
    from app.domain.user.exceptions import AccountDeletedError, AccountDeletionPendingError
    from app.domain.user.service import AccountState, account_state

    state = account_state(session, sub)
    if state == AccountState.DELETED:
        raise AccountDeletedError()
    if state == AccountState.DORMANT:
        raise AccountDeletionPendingError()
    if app_config.settings.CONSENT_ENFORCED and consent_pending(session, sub):
        raise ConsentRequiredError()


def _result(data: Any) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(text=json.dumps(data, ensure_ascii=False))],
        structured_content=data,
    )


def _error(status_code: int, detail: Any) -> CallToolResult:
    data = {"status_code": status_code, "detail": detail}
    return CallToolResult(content=[TextContent(text=json.dumps(data, ensure_ascii=False))], is_error=True)


async def call_tool(name: str, arguments: dict[str, Any] | None, connection: HTTPConnection) -> CallToolResult:
    """도구를 실행한다. 모르는 도구는 JSON-RPC 오류(Invalid params)다

    인자 검증 → 읽기 세션으로 계정 확인 → 선언한 세션으로 도구 실행. 인자가 틀리면 DB에 닿지 않는다
    """
    entry = TOOLS.get(name)
    if entry is None:
        raise MCPError(INVALID_PARAMS, f"Unknown tool: {name}")
    try:
        args = entry.arguments.model_validate(arguments or {})
    except ValidationError as e:
        return _error(422, json.loads(e.json(include_url=False)))

    user: CurrentUser = connection.state.mcp_user
    try:
        async with read_session(connection) as session:
            ensure_account_usable(session, user.sub)
        async with entry.session(connection) as session:
            data = entry.run(session, user, args)
    except DomainException as e:
        return _error(e.status_code, e.detail)
    except HTTPException as e:
        return _error(e.status_code, e.detail)
    return _result(data)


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


# ============ 출력 ============

def _dump(model: type[BaseModel], value: BaseModel) -> dict:
    """REST의 response_model과 같은 모양 (FastAPI처럼 dict로 바꾼 뒤 그 모델로 검증해 JSON으로 만든다)"""
    return model.model_validate(value.model_dump()).model_dump(mode="json")


def _page(items: list[dict], args: _Page) -> dict:
    end = args.offset + args.limit
    return {
        "items": items[args.offset:end],
        "total": len(items),
        "next_offset": end if end < len(items) else None,
    }


def _tz(args: _Timezone):
    return parse_timezone(args.timezone) if args.timezone else None


# ============ 일정 (app/api/v1/schedules.py와 같은 서비스 호출) ============

@tool(
    "list_schedules",
    title="List schedules",
    description=(
        "List the user's schedules that overlap a date range. Recurring schedules are expanded into occurrences; "
        "an occurrence has parent_id (the recurring schedule) and instance_start."
    ),
    arguments=ListSchedulesArgs,
    session=read_session,
)
def list_schedules(session: Session, user: CurrentUser, args: ListSchedulesArgs) -> dict:
    service = ScheduleService(session, user)
    tz = _tz(args)
    items = []
    if args.scope in (ResourceScope.MINE, ResourceScope.ALL):
        for schedule in service.get_schedules_by_date_range(
                start_date=args.start_date, end_date=args.end_date, tag_ids=args.tag_ids, group_ids=args.group_ids,
        ):
            items.append(_dump(ScheduleRead, service.to_read_dto(schedule, is_shared=False).to_timezone(tz)))
    if args.scope in (ResourceScope.SHARED, ResourceScope.ALL):
        for schedule in service.get_shared_schedules_by_date_range(start_date=args.start_date, end_date=args.end_date):
            items.append(_dump(ScheduleRead, service.to_read_dto(schedule, is_shared=True).to_timezone(tz)))
    return _page(items, args)


@tool(
    "get_schedule",
    title="Get a schedule",
    description="Get one schedule, or one occurrence of a recurring schedule.",
    arguments=GetScheduleArgs,
    session=read_session,
)
def get_schedule(session: Session, user: CurrentUser, args: GetScheduleArgs) -> dict:
    service = ScheduleService(session, user)
    if args.instance_start:
        schedule, is_shared = service.get_recurring_instance(args.schedule_id, args.instance_start)
    else:
        schedule, is_shared = service.get_schedule_with_access_check(args.schedule_id)
    return _dump(ScheduleRead, service.to_read_dto(schedule, is_shared=is_shared).to_timezone(_tz(args)))


@tool(
    "create_schedule",
    title="Create a schedule",
    description="Create a schedule for the user. Optionally create a todo with it (create_todo_options).",
    arguments=CreateScheduleArgs,
    session=write_session,
)
def create_schedule(session: Session, user: CurrentUser, args: CreateScheduleArgs) -> dict:
    schedule = ScheduleService(session, user).create_schedule(args.schedule)
    return _dump(ScheduleRead, ScheduleRead.model_validate(schedule).to_timezone(_tz(args)))


@tool(
    "update_schedule",
    title="Update a schedule",
    description=(
        "Change fields of one of the user's schedules. With instance_start, only that occurrence of a recurring "
        "schedule changes."
    ),
    arguments=UpdateScheduleArgs,
    session=write_session,
    destructive=True,
    idempotent=True,
)
def update_schedule(session: Session, user: CurrentUser, args: UpdateScheduleArgs) -> dict:
    service = ScheduleService(session, user)
    if args.instance_start:
        schedule = service.update_recurring_instance(args.schedule_id, args.instance_start, args.changes)
    else:
        schedule = service.update_schedule(args.schedule_id, args.changes)
    return _dump(ScheduleRead, ScheduleRead.model_validate(schedule).to_timezone(_tz(args)))


@tool(
    "delete_schedule",
    title="Delete a schedule",
    description=(
        "Delete one of the user's schedules. With instance_start, only that occurrence of a recurring schedule "
        "is deleted."
    ),
    arguments=DeleteScheduleArgs,
    session=write_session,
    destructive=True,
    idempotent=True,
)
def delete_schedule(session: Session, user: CurrentUser, args: DeleteScheduleArgs) -> dict:
    service = ScheduleService(session, user)
    if args.instance_start:
        service.delete_recurring_instance(
            args.schedule_id, args.instance_start, args.source_todo_policy, args.linked_timer_policy,
        )
    else:
        service.delete_schedule(args.schedule_id, args.source_todo_policy, args.linked_timer_policy)
    return {"ok": True}


# ============ 할 일 (app/api/v1/todos.py와 같은 서비스 호출) ============

def _todo_read(session: Session, user: CurrentUser, todo, *, is_shared: bool, **kwargs) -> TodoRead:
    """연관 일정을 붙인 TodoRead (REST 경로와 같은 조립)"""
    from app.api.v1.todos import _get_related_schedule_reads

    schedule_reads = _get_related_schedule_reads(todo, ScheduleService(session, user), is_shared=is_shared)
    return TodoService(session, user).to_read_dto(todo, is_shared=is_shared, schedules=schedule_reads, **kwargs)


@tool(
    "list_todos",
    title="List todos",
    description=(
        "List the user's todos, ordered by status, then deadline, then newest first. "
        "parent_id links a todo to its parent todo."
    ),
    arguments=ListTodosArgs,
    session=read_session,
)
def list_todos(session: Session, user: CurrentUser, args: ListTodosArgs) -> dict:
    service = TodoService(session, user)
    tz = _tz(args)
    items = []
    if args.scope in (ResourceScope.MINE, ResourceScope.ALL):
        result = service.get_all_todos(tag_ids=args.tag_ids, todo_group_ids=args.todo_group_ids)
        for todo in result.todos:
            reason = result.include_reason_by_id.get(todo.id, TodoIncludeReason.MATCH)
            items.append(_dump(TodoRead, _todo_read(session, user, todo, is_shared=False, include_reason=reason)
                               .to_timezone(tz)))
    if args.scope in (ResourceScope.SHARED, ResourceScope.ALL):
        for todo in service.get_shared_todos():
            if args.todo_group_ids and todo.todo_group_id not in args.todo_group_ids:
                continue
            if args.tag_ids and not all(tag_id in {tag.id for tag in todo.tags} for tag_id in args.tag_ids):
                continue
            items.append(_dump(TodoRead, _todo_read(session, user, todo, is_shared=True).to_timezone(tz)))
    return _page(items, args)


@tool(
    "get_todo",
    title="Get a todo",
    description="Get one todo with its deadline schedules.",
    arguments=GetTodoArgs,
    session=read_session,
)
def get_todo(session: Session, user: CurrentUser, args: GetTodoArgs) -> dict:
    todo, is_shared = TodoService(session, user).get_todo_with_access_check(args.todo_id)
    return _dump(TodoRead, _todo_read(session, user, todo, is_shared=is_shared).to_timezone(_tz(args)))


@tool(
    "create_todo",
    title="Create a todo",
    description="Create a todo for the user.",
    arguments=CreateTodoArgs,
    session=write_session,
)
def create_todo(session: Session, user: CurrentUser, args: CreateTodoArgs) -> dict:
    todo = TodoService(session, user).create_todo(args.todo)
    return _dump(TodoRead, _todo_read(session, user, todo, is_shared=False).to_timezone(_tz(args)))


@tool(
    "update_todo",
    title="Update a todo",
    description="Change fields of one of the user's todos, for example its status, title or deadline.",
    arguments=UpdateTodoArgs,
    session=write_session,
    destructive=True,
    idempotent=True,
)
def update_todo(session: Session, user: CurrentUser, args: UpdateTodoArgs) -> dict:
    todo = TodoService(session, user).update_todo(args.todo_id, args.changes)
    return _dump(TodoRead, _todo_read(session, user, todo, is_shared=False).to_timezone(_tz(args)))


@tool(
    "delete_todo",
    title="Delete a todo",
    description="Delete one of the user's todos.",
    arguments=DeleteTodoArgs,
    session=write_session,
    destructive=True,
    idempotent=True,
)
def delete_todo(session: Session, user: CurrentUser, args: DeleteTodoArgs) -> dict:
    TodoService(session, user).delete_todo(args.todo_id, args.linked_schedule_policy, args.linked_timer_policy)
    return {"ok": True}
