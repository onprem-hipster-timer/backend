"""
MCP 공개 범위 도구 (app/api/v1/visibility.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다.
주인 확인과 본문 검증은 REST 경로가 한다.
get_visibility는 읽기 도구다. set_visibility는 PATCH를 불러 준 필드만 바꾸고, 쓰기 scope 대신
공개 범위 scope(MCP_VISIBILITY_SCOPE)를 요구한다. 두 도구 모두 resource_type은 일정·할 일·미팅만 받는다

테스트: tests/mcp/test_visibility.py
"""
from app.api.v1 import visibility
from app.mcp.common.tool import McpTool

_RESOURCE_TYPE_DESCRIPTION = "The kind of item: schedule, todo or meeting."
_RESOURCE_ID_DESCRIPTION = (
    "The item's id. For an occurrence of a recurring schedule: its parent_id (the recurring schedule); "
    "the visibility applies to the whole series, and one occurrence cannot have its own."
)
_RESOURCE_TYPES = {"resource_type": ("schedule", "todo", "meeting")}

VISIBILITY_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="get_visibility",
        title="Get visibility",
        description=(
            "Get who can see one of the user's schedules, todos or meetings: the level and the user ids, emails and "
            "domains it is shared with. Not found for one of the user's own items means its visibility was never "
            "set, so it is private (only the user)."
        ),
        arguments={"resource_type": _RESOURCE_TYPE_DESCRIPTION, "resource_id": _RESOURCE_ID_DESCRIPTION},
        route=visibility.get_visibility,
        path_enums=_RESOURCE_TYPES,
    ),
    McpTool(
        name="set_visibility",
        title="Set visibility",
        description=(
            "Set who can see one of the user's schedules, todos or meetings: only the user, the user's friends, "
            "selected friends, signed-in users with listed emails or email domains, or public. A public item is "
            "visible to other signed-in users; a public meeting is also visible to people who are not signed in. "
            "Only the fields given change. While the level stays the same, the people it is shared with stay unless "
            "removed; changing the level discards the lists of the previous level. Use it when the user asks to "
            "change who can see the item."
        ),
        arguments={
            "resource_type": _RESOURCE_TYPE_DESCRIPTION,
            "resource_id": _RESOURCE_ID_DESCRIPTION,
            "changes": (
                "Only the fields to change. level is the visibility: private (only the user), friends (all of the "
                "user's friends), selected (the friends in the user id list), allowed_emails (signed-in users whose "
                "verified email is in the email list or whose email domain is in the domain list) or public "
                "(other signed-in users, and for a meeting also people who are not signed in); without level the "
                "level stays. Use add_user_ids and remove_user_ids (level selected), "
                "and add_emails, remove_emails, add_domains and remove_domains (level allowed_emails) to change who "
                "it is shared with; a list the level does not use is an error. Changing level to a different level "
                "discards the lists of the previous level."
            ),
        },
        route=visibility.patch_visibility,
        body="changes",
        destructive=True,
        idempotent=True,
        open_world=True,
        scope="MCP_VISIBILITY_SCOPE",
        path_enums=_RESOURCE_TYPES,
    ),
)
