"""
MCP 일정 도구 (app/api/v1/schedules.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다

테스트: tests/mcp/test_tools.py
"""
from app.api.v1 import schedules
from app.mcp.common.dto import SCOPE_DESCRIPTION, TIMEZONE_DESCRIPTION
from app.mcp.common.tool import McpTool
from app.mcp.schedule.dto import AllDayInput

_INSTANCE_START_DESCRIPTION = (
    "For one occurrence of a recurring schedule: its instance_start from list_schedules, "
    "with schedule_id set to the occurrence's parent_id."
)

SCHEDULE_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_schedules",
        title="List schedules",
        description=(
            "List the user's schedules that overlap a date range. Recurring schedules are expanded into occurrences; "
            "an occurrence has parent_id (the recurring schedule) and instance_start."
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "start_date": "Start of the range (ISO 8601).",
            "end_date": "End of the range (ISO 8601).",
            "scope": SCOPE_DESCRIPTION,
            "tag_ids": "Only schedules that have all of these tags. Tag ids come from list_tag_groups.",
            "group_ids": (
                "Only schedules that have a tag in one of these tag groups. Group ids come from list_tag_groups."
            ),
            "title": (
                "Only schedules whose title matches this PostgreSQL regular expression anywhere in the title. "
                "Case-sensitive unless it starts with (?i). Use \\y for a word boundary: \\b is a backspace. "
                "An occurrence is matched by its own title."
            ),
        },
        route=schedules.read_schedules,
    ),
    McpTool(
        name="get_schedule",
        title="Get a schedule",
        description="Get one schedule, or one occurrence of a recurring schedule.",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "schedule_id": None,
            "instance_start": _INSTANCE_START_DESCRIPTION,
        },
        route=schedules.read_schedule,
    ),
    McpTool(
        name="create_schedule",
        title="Create a schedule",
        description="Create a schedule for the user. Optionally create a todo with it (create_todo_options).",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "schedule": (
                "The new schedule. Times are ISO 8601; a time without an offset is UTC. "
                "start_time and end_time are required unless all_day is given. "
                "recurrence_rule is an RFC 5545 RRULE without the 'RRULE:' prefix, e.g. FREQ=WEEKLY;BYDAY=MO. "
                "To end the series, add COUNT or UNTIL in UTC (e.g. UNTIL=20261231T235959Z) to the rule, "
                "or give recurrence_end."
            ),
        },
        route=schedules.create_schedule,
        body="schedule",
        body_input=AllDayInput,
    ),
    McpTool(
        name="update_schedule",
        title="Update a schedule",
        description=(
            "Change fields of one of the user's schedules. With instance_start, only that occurrence of a recurring "
            "schedule changes."
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "schedule_id": None,
            "instance_start": _INSTANCE_START_DESCRIPTION,
            "changes": "Only the fields to change. null clears a field.",
        },
        route=schedules.update_schedule,
        body="changes",
        body_input=AllDayInput,
        destructive=True,
        idempotent=True,
        open_world=True,
    ),
    McpTool(
        name="delete_schedule",
        title="Delete a schedule",
        description=(
            "Delete one of the user's schedules. With instance_start, only that occurrence of a recurring schedule "
            "is deleted."
        ),
        arguments={
            "schedule_id": None,
            "instance_start": _INSTANCE_START_DESCRIPTION,
            "source_todo_policy": (
                "Required when the schedule is the deadline of a todo (source_todo_id is set): "
                "clear_deadline removes the todo's deadline, keep_deadline keeps it."
            ),
            "linked_timer_policy": "Required when timers are linked to the schedule: delete them or unlink them.",
        },
        route=schedules.delete_schedule,
        destructive=True,
        idempotent=True,
    ),
)
