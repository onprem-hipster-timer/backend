"""
MCP 태그 도구 (app/api/v1/tags.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다.
태그는 늘 태그 그룹에 속하므로 태그 그룹 목록이 모든 태그를 담는다

테스트: tests/mcp/test_group_lists.py
"""
from app.api.v1 import tags
from app.mcp.common.dto import PageArgs
from app.mcp.common.page import page
from app.mcp.common.tool import McpTool

TAG_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_tag_groups",
        title="List tag groups",
        description=(
            "List the user's tag groups with their tags. Every tag belongs to a tag group. "
            "A tag's id goes in tag_ids of list_schedules and list_todos, a group's id in group_ids of list_schedules."
        ),
        arguments={},
        route=tags.read_tag_groups,
        local=PageArgs,
        result=page,
    ),
)
