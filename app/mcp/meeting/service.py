"""
MCP 미팅 도구의 방식별 기본값과 결과의 공유 링크

daily와 weekly는 하루 전체(start_time·end_time 00:00)이고, weekly는 정확히 7일이다 (MeetingCreate.validate_mode).
hourly는 기본값이 없다.
미팅 결과의 url은 앱의 미팅 화면 주소(<MCP_APP_URL>/meetings/<id>)이고, 앱의 공유 버튼이 복사하는 링크와 같다.
MCP_APP_URL이 비어 있으면 넣지 않는다

테스트: tests/mcp/test_meeting.py
"""
from datetime import date, time, timedelta

import app.core.config as app_config
from app.domain.meeting.schema.dto import WEEKLY_DAYS, MeetingUpdate
from app.models.meeting import MeetingMode

_WHOLE_DAY = time(0, 0)

# 방식마다 기본값을 채우는 필드. 이 필드를 함께 주면 MeetingModeInput이 거절한다
FILLED_FIELDS: dict[MeetingMode, tuple[str, ...]] = {
    MeetingMode.DAILY: ("start_time", "end_time"),
    MeetingMode.WEEKLY: ("start_time", "end_time", "end_date"),
}


def mode_defaults(mode: MeetingMode, start_date: date | None) -> MeetingUpdate:
    """mode가 정하는 필드만 담은 MeetingUpdate. daily는 하루 전체, weekly는 그에 더해 start_date의 6일 뒤 종료일.
    hourly는 빈 MeetingUpdate"""
    if mode == MeetingMode.DAILY:
        return MeetingUpdate(start_time=_WHOLE_DAY, end_time=_WHOLE_DAY)
    if mode == MeetingMode.WEEKLY:
        return MeetingUpdate(
            start_time=_WHOLE_DAY, end_time=_WHOLE_DAY, end_date=start_date + timedelta(days=WEEKLY_DAYS - 1),
        )
    return MeetingUpdate()


def with_url(meeting: dict) -> dict:
    """meeting(REST 응답)에 앱의 미팅 화면 주소 url을 더한 것. MCP_APP_URL이 비어 있으면 meeting 그대로"""
    app_url = app_config.settings.MCP_APP_URL
    if not app_url:
        return meeting
    return {**meeting, "url": f"{app_url.removesuffix('/')}/meetings/{meeting['id']}"}
