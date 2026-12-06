"""
MCP 할 일 도구의 인자 (app/mcp/todo/tools.py). 본문은 REST의 DTO 그대로다
"""
from uuid import UUID

from pydantic import Field

from app.core.base_model import CustomModel
from app.core.constants import ResourceScope
from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy
from app.domain.todo.schema.dto import TodoCreate, TodoUpdate
from app.mcp.common.dto import SCOPE_DESCRIPTION, PageArgs, TimezoneArgs

class ListTodosArgs(TimezoneArgs, PageArgs):
    scope: ResourceScope = Field(ResourceScope.MINE, description=SCOPE_DESCRIPTION)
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
