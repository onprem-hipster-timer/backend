"""
MCP 도구 DTO

- McpTool: 도구 하나의 정의 (에이전트에 보이는 이름·설명·인자 모델, 부르는 REST 경로, 결과 모양)
- 도구 인자: 도구마다 받는 입력. 일정·할 일의 본문은 REST의 DTO 그대로다
"""
import json
import string
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlencode
from uuid import UUID

from mcp_types import Tool, ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field

from app.core.base_model import CustomModel
from app.core.constants import ResourceScope
from app.domain.schedule.enums import SourceTodoPolicy
from app.domain.schedule.schema.dto import ScheduleCreate, ScheduleUpdate
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy
from app.domain.todo.schema.dto import TodoCreate, TodoUpdate

# 목록 도구 한 번의 응답에 담는 최대 개수. 응답 크기를 클라이언트의 컨텍스트에 맞게 묶는다
PAGE_LIMIT_DEFAULT = 50
PAGE_LIMIT_MAX = 200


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


# ============ 도구 정의 ============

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


# ============ 도구 인자 ============

class TimezoneArgs(CustomModel):
    timezone: str | None = Field(
        None,
        description="Timezone for the times in the result, e.g. UTC, +09:00, Asia/Seoul. UTC when omitted.",
    )


class PageArgs(CustomModel):
    limit: int = Field(PAGE_LIMIT_DEFAULT, ge=1, le=PAGE_LIMIT_MAX, description="Maximum number of items to return.")
    offset: int = Field(0, ge=0, description="Number of items to skip. Use next_offset from the previous result.")


_SCOPE_DESCRIPTION = "mine: the user's own items. shared: items other users shared with the user. all: both."
_INSTANCE_START_DESCRIPTION = (
    "For one occurrence of a recurring schedule: its instance_start from list_schedules, "
    "with schedule_id set to the occurrence's parent_id."
)


class ListSchedulesArgs(TimezoneArgs, PageArgs):
    start_date: datetime = Field(description="Start of the range (ISO 8601).")
    end_date: datetime = Field(description="End of the range (ISO 8601).")
    scope: ResourceScope = Field(ResourceScope.MINE, description=_SCOPE_DESCRIPTION)
    tag_ids: list[UUID] | None = Field(None, description="Only schedules that have all of these tags.")
    group_ids: list[UUID] | None = Field(None, description="Only schedules that have a tag in one of these tag groups.")


class GetScheduleArgs(TimezoneArgs):
    schedule_id: UUID
    instance_start: datetime | None = Field(None, description=_INSTANCE_START_DESCRIPTION)


class CreateScheduleArgs(TimezoneArgs):
    schedule: ScheduleCreate = Field(
        description=(
            "The new schedule. Times are ISO 8601; a time without an offset is UTC. "
            "recurrence_rule is an RFC 5545 RRULE without the 'RRULE:' prefix, e.g. FREQ=WEEKLY;BYDAY=MO."
        ),
    )


class UpdateScheduleArgs(TimezoneArgs):
    schedule_id: UUID
    instance_start: datetime | None = Field(None, description=_INSTANCE_START_DESCRIPTION)
    changes: ScheduleUpdate = Field(description="Only the fields to change. null clears a field.")


class DeleteScheduleArgs(CustomModel):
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


class ListTodosArgs(TimezoneArgs, PageArgs):
    scope: ResourceScope = Field(ResourceScope.MINE, description=_SCOPE_DESCRIPTION)
    tag_ids: list[UUID] | None = Field(None, description="Only todos that have all of these tags (and their ancestors).")
    todo_group_ids: list[UUID] | None = Field(None, description="Only todos in these todo groups.")


class GetTodoArgs(TimezoneArgs):
    todo_id: UUID


class CreateTodoArgs(TimezoneArgs):
    todo: TodoCreate = Field(
        description=(
            "The new todo. Without todo_group_id it goes to the default group. "
            "A deadline (ISO 8601, UTC without an offset) also creates a schedule at that time."
        ),
    )


class UpdateTodoArgs(TimezoneArgs):
    todo_id: UUID
    changes: TodoUpdate = Field(
        description=(
            "Only the fields to change. Set status to DONE to complete the todo. "
            "deadline: null removes the deadline and needs linked_schedule_policy when the todo has a deadline schedule."
        ),
    )


class DeleteTodoArgs(CustomModel):
    todo_id: UUID
    linked_schedule_policy: LinkedSchedulePolicy | None = Field(
        None,
        description="Required when the todo has a deadline schedule: delete it or unlink it.",
    )
    linked_timer_policy: LinkedTimerPolicy | None = Field(
        None,
        description="Required when timers are linked to the todo: delete them or unlink them.",
    )
