"""
MCP 할 일 도구 (app/api/v1/todos.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다

테스트: tests/mcp/test_tools.py, tests/mcp/test_group_lists.py
"""
from app.api.v1 import todos
from app.mcp.common.dto import SCOPE_DESCRIPTION, TIMEZONE_DESCRIPTION
from app.mcp.common.tool import McpTool
from app.mcp.todo.service import slim_todo

_SCHEDULES_NOTE = "A todo's schedules carry only id, start_time and end_time unless full is true."
_LINK_NOTE = (
    "When the user already has a schedule for this todo, pass its id as schedule_id instead of a deadline, "
    "which would create another schedule (find the id with list_schedules or get_schedule, or take the one "
    "create_schedule returned). The deadline then follows that schedule's start_time; send schedule_id or "
    "deadline, not both."
)

TODO_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_todos",
        title="List todos",
        description=(
            "List the user's todos, ordered by status, then deadline, then newest first. "
            "parent_id links a todo to its parent todo. With tag_ids, status, deadline_start or deadline_end, "
            "the user's own todos that match come with their ancestors; an ancestor that does not match has "
            "include_reason ANCESTOR. " + _SCHEDULES_NOTE
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "scope": SCOPE_DESCRIPTION,
            "tag_ids": (
                "Only todos that have all of these tags (and their ancestors). Tag ids come from list_tag_groups."
            ),
            "todo_group_ids": "Only todos in these todo groups. Todo group ids come from list_todo_groups.",
            "status": "Only todos with one of these statuses.",
            "deadline_start": (
                "Only todos with a deadline at or after this time (ISO 8601; UTC without an offset). "
                "Todos without a deadline are left out."
            ),
            "deadline_end": (
                "Only todos with a deadline before this time (ISO 8601; UTC without an offset). "
                "Todos without a deadline are left out."
            ),
        },
        route=todos.read_todos,
        shape=slim_todo,
    ),
    McpTool(
        name="list_todo_groups",
        title="List todo groups",
        description=(
            "List the user's existing todo groups, the default group first. A group's id goes in todo_group_ids of "
            "list_todos and todo_group_id of create_todo; create_todo without todo_group_id uses the default group."
        ),
        arguments={},
        route=todos.read_todo_groups,
    ),
    McpTool(
        name="create_todo_group",
        title="Create a todo group",
        description=(
            "Create a todo group for the user. Check list_todo_groups first so you do not create a group that "
            "already exists. Put the new group's id in todo_group_id of create_todo or update_todo."
        ),
        arguments={"group": "The new group. color is a hex code such as #FF5733."},
        route=todos.create_todo_group,
        body="group",
    ),
    McpTool(
        name="get_todo",
        title="Get a todo",
        description="Get one todo with its deadline schedules. " + _SCHEDULES_NOTE,
        arguments={"timezone": TIMEZONE_DESCRIPTION, "todo_id": None},
        route=todos.read_todo,
        shape=slim_todo,
    ),
    McpTool(
        name="create_todo",
        title="Create a todo",
        description="Create a todo for the user.",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "todo": (
                "The new todo. Without todo_group_id it goes to the default group. "
                "A deadline (ISO 8601, UTC without an offset) also creates a schedule at that time. " + _LINK_NOTE
            ),
        },
        route=todos.create_todo,
        body="todo",
        shape=slim_todo,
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
                "schedule. " + _LINK_NOTE + " schedule_id needs linked_schedule_policy when the todo already has "
                "another deadline schedule."
            ),
        },
        route=todos.update_todo,
        body="changes",
        shape=slim_todo,
        destructive=True,
        idempotent=True,
        open_world=True,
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
        route=todos.delete_todo,
        destructive=True,
        idempotent=True,
    ),
)
