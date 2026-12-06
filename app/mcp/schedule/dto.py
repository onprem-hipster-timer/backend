"""
MCP 일정 도구의 인자 (app/mcp/schedule/tools.py). 본문은 REST의 DTO 그대로다
"""
from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.core.base_model import CustomModel
from app.core.constants import ResourceScope
from app.domain.schedule.enums import SourceTodoPolicy
from app.domain.schedule.schema.dto import ScheduleCreate, ScheduleUpdate
from app.domain.timer.enums import LinkedTimerPolicy
from app.mcp.common.dto import SCOPE_DESCRIPTION, PageArgs, TimezoneArgs

_INSTANCE_START_DESCRIPTION = (
    "For one occurrence of a recurring schedule: its instance_start from list_schedules, "
    "with schedule_id set to the occurrence's parent_id."
)


class ListSchedulesArgs(TimezoneArgs, PageArgs):
    start_date: datetime = Field(description="Start of the range (ISO 8601).")
    end_date: datetime = Field(description="End of the range (ISO 8601).")
    scope: ResourceScope = Field(ResourceScope.MINE, description=SCOPE_DESCRIPTION)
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
