"""
MCP 공개 범위 도구 (app/api/v1/visibility.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다.
주인 확인과 본문 검증은 REST 경로가 한다.
set_visibility는 쓰기 scope 대신 공개 범위 scope(MCP_VISIBILITY_SCOPE)를 요구하고, resource_type은 일정·할 일·미팅만 받는다

테스트: tests/mcp/test_visibility.py
"""
from app.api.v1 import visibility
from app.mcp.common.tool import McpTool

VISIBILITY_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="set_visibility",
        title="Set visibility",
        description=(
            "Set who can see one of the user's schedules, todos or meetings. YOU MUST have the user's explicit "
            "permission before calling this tool: ask first, and never change visibility or make an item public on "
            "your own."
        ),
        arguments={
            "resource_type": "The kind of item: schedule, todo or meeting.",
            "resource_id": (
                "The item's id. For an occurrence of a recurring schedule: its parent_id (the recurring schedule); "
                "the visibility applies to the whole series, and one occurrence cannot have its own."
            ),
            "visibility": (
                "level is the new visibility: private (only the user), friends (all of the user's friends), "
                "selected (the friends in allowed_user_ids), allowed_emails (signed-in users whose verified email is "
                "in allowed_emails or whose email domain is in allowed_domains) or public (everyone). "
                "allowed_user_ids applies only to selected, and allowed_emails and allowed_domains only to "
                "allowed_emails."
            ),
        },
        route=visibility.set_visibility,
        body="visibility",
        destructive=True,
        idempotent=True,
        scope="MCP_VISIBILITY_SCOPE",
        path_enums={"resource_type": ("schedule", "todo", "meeting")},
    ),
)
