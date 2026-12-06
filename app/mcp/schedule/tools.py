"""
MCP 일정 도구 (app/api/v1/schedules.py)

테스트: tests/mcp/test_tools.py
"""
from app.mcp.common.page import PAGE_ARGUMENTS, page
from app.mcp.common.tool import McpTool
from app.mcp.schedule.dto import (
    CreateScheduleArgs,
    DeleteScheduleArgs,
    GetScheduleArgs,
    ListSchedulesArgs,
    UpdateScheduleArgs,
)

SCHEDULE_TOOLS: tuple[McpTool, ...] = (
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
        local=PAGE_ARGUMENTS,
        result=page,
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
)
