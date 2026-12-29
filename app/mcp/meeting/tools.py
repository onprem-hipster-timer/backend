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
        open_world=True,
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
    McpTool(
        name="join_meeting",
        title="Join a meeting",
        description=(
            "Join a meeting the user can see as a participant, to answer its times with set_meeting_availability. "
            "Returns the user's participant; if the user already joined, returns the same participant and changes "
            "its display_name to the one given."
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "meeting_id": None,
            "participant": "display_name is the name other participants see.",
        },
        route=meetings.create_participant,
        body="participant",
        destructive=True,
        idempotent=True,
        open_world=True,
    ),
    McpTool(
        name="set_meeting_availability",
        title="Set meeting availability",
        description=(
            "Replace all of the user's answers for a meeting with time_slots. participant_id is the id join_meeting "
            "returns. Each slot is a half-open range [start_time, end_time) in ISO 8601 with an offset (UTC without "
            "one) and kind available (default) or unavailable; available and unavailable slots must not overlap. "
            "Times left out stay unanswered. A participant counts for a result cell only when its slots cover the "
            "whole cell, so use the meeting's dates, start_time, end_time, time_slot_minutes and timezone from "
            "get_meeting. For daily and weekly meetings a day is from 00:00 to the next day's 00:00 in the meeting's "
            "timezone."
        ),
        arguments={
            "timezone": TIMEZONE_DESCRIPTION,
            "meeting_id": None,
            "participant_id": None,
            "time_slots": "All of the user's answers for the meeting. An empty list clears them.",
        },
        route=meetings.set_availability,
        body="time_slots",
        destructive=True,
        idempotent=True,
        open_world=True,
    ),
    McpTool(
        name="get_meeting_availability",
        title="Get meeting availability",
        description="List every participant of a meeting the user can see, each with the time slots they answered.",
        arguments={"timezone": TIMEZONE_DESCRIPTION, "meeting_id": None},
        route=meetings.get_availability,
    ),
    McpTool(
        name="get_meeting_result",
        title="Get a meeting result",
        description=(
            "Get the result of a meeting the user can see: for each cell of the meeting (its dates split by "
            "time_slot_minutes), count is how many participants are available for the whole cell and "
            "unavailable_count how many are not. participant_count includes participants who have not answered."
        ),
        arguments={"timezone": TIMEZONE_DESCRIPTION, "meeting_id": None},
        route=meetings.get_meeting_result,
    ),
)
