"""
MCP 미팅 도구 (app/api/v1/meetings.py)

도구마다 REST 경로의 함수(route)와 인자 이름·설명만 둔다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서,
인자의 타입·기본값·필수 여부와 본문 스키마는 앱의 OpenAPI 문서에서 읽는다

테스트: tests/mcp/test_meeting.py
"""
from app.api.v1 import meetings
from app.mcp.common.dto import TIMEZONE_DESCRIPTION
from app.mcp.common.tool import McpTool
from app.mcp.meeting.dto import MeetingModeInput
from app.mcp.meeting.service import with_url

_MODE_DESCRIPTION = (
    "mode is how participants answer: hourly picks times between start_time and end_time on each meeting date "
    "(at most 7 meeting dates), daily picks whole dates, weekly picks weekdays. "
    "For daily the server sets start_time and end_time to 00:00 (the whole day); for weekly it also sets end_date "
    "to start_date + 6 days, so give start_date with it. Do not give the fields the mode sets. "
    "Dates are YYYY-MM-DD and times HH:MM in the meeting's IANA timezone; end_time 00:00 is the end of the day."
)

_URL_DESCRIPTION = (
    "The result's url is the meeting's link to share with participants. A new meeting is private, so others can open "
    "the link only after set_visibility lets them; allow_guests needs public visibility."
)

MEETING_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_meetings",
        title="List meetings",
        description="List the meetings the user created.",
        arguments={"timezone": TIMEZONE_DESCRIPTION},
        route=meetings.read_meetings,
        extend=with_url,
    ),
    McpTool(
        name="get_meeting",
        title="Get a meeting",
        description="Get one meeting the user can see. " + _URL_DESCRIPTION,
        arguments={"timezone": TIMEZONE_DESCRIPTION, "meeting_id": None},
        route=meetings.read_meeting,
        extend=with_url,
    ),
    McpTool(
        name="create_meeting",
        title="Create a meeting",
        description="Create a meeting to find a time with others. The user becomes its owner. " + _URL_DESCRIPTION,
        arguments={"timezone": TIMEZONE_DESCRIPTION, "meeting": "The new meeting. " + _MODE_DESCRIPTION},
        route=meetings.create_meeting,
        body="meeting",
        body_input=MeetingModeInput,
        extend=with_url,
    ),
    McpTool(
        name="update_meeting",
        title="Update a meeting",
        description="Change fields of a meeting the user owns.",
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "meeting_id": None,
            "changes": "Only the fields to change. " + _MODE_DESCRIPTION,
        },
        route=meetings.update_meeting,
        body="changes",
        body_input=MeetingModeInput,
        extend=with_url,
        destructive=True,
        idempotent=True,
    ),
    McpTool(
        name="delete_meeting",
        title="Delete a meeting",
        description="Delete a meeting the user owns.",
        arguments={"meeting_id": None},
        route=meetings.delete_meeting,
        destructive=True,
        idempotent=True,
    ),
)
