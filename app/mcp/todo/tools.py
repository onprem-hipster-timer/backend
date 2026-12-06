"""
MCP 할 일 도구 (app/api/v1/todos.py)

인자의 타입·기본값·필수 여부와 본문 스키마는 REST 경로의 것이다 (앱의 OpenAPI 문서). 여기에는 인자 이름과 설명만 둔다

테스트: tests/mcp/test_tools.py
"""
from app.mcp.common.dto import SCOPE_DESCRIPTION, TIMEZONE_DESCRIPTION, PageArgs
from app.mcp.common.page import page
from app.mcp.common.tool import McpTool

TODO_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_todos",
        title="List todos",
        description=(
            "List the user's todos, ordered by status, then deadline, then newest first. "
            "parent_id links a todo to its parent todo."
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "scope": SCOPE_DESCRIPTION,
            "tag_ids": "Only todos that have all of these tags (and their ancestors).",
            "todo_group_ids": "Only todos in these todo groups.",
        },
        method="GET",
        path="/v1/todos",
        local=PageArgs,
        result=page,
    ),
    McpTool(
        name="get_todo",
        title="Get a todo",
        description="Get one todo with its deadline schedules.",
        arguments={"timezone": TIMEZONE_DESCRIPTION, "todo_id": None},
        method="GET",
        path="/v1/todos/{todo_id}",
    ),
    McpTool(
        name="create_todo",
        title="Create a todo",
        description="Create a todo for the user.",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "todo": (
                "The new todo. Without todo_group_id it goes to the default group. "
                "A deadline (ISO 8601, UTC without an offset) also creates a schedule at that time."
            ),
        },
        method="POST",
        path="/v1/todos",
        body="todo",
    ),
    McpTool(
        name="update_todo",
        title="Update a todo",
        description="Change fields of one of the user's todos, for example its status, title or deadline.",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "todo_id": None,
            "changes": (
                "Only the fields to change. Set status to DONE to complete the todo. "
                "deadline: null removes the deadline and needs linked_schedule_policy when the todo has a deadline "
                "schedule."
            ),
        },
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
        arguments={
            "todo_id": None,
            "linked_schedule_policy": "Required when the todo has a deadline schedule: delete it or unlink it.",
            "linked_timer_policy": "Required when timers are linked to the todo: delete them or unlink them.",
        },
        method="DELETE",
        path="/v1/todos/{todo_id}",
        destructive=True,
        idempotent=True,
    ),
)
