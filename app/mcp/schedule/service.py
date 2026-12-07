"""
MCP 일정 도구의 종일 일정 (all_day)

all_day의 날짜로 일정의 시작·종료 시각을 채운다. 시작은 그 날짜 00:00, 종료는 마지막 날짜 23:59이고,
시각은 도구의 timezone 인자로 정한다. 앱이 종일 일정으로 보여 주는 시각과 같다 (frontend schedule_formatters.dart isAllDay)

테스트: tests/mcp/test_all_day.py
"""
from datetime import datetime, time
from typing import Any

from app.domain.dateutil.service import parse_timezone
from app.mcp.schedule.dto import AllDayArgs
from app.mcp.schedule.exceptions import AllDayTimesGivenError, AllDayTimezoneRequiredError

_DAY_START = time(0, 0)
_DAY_END = time(23, 59)


def fill_all_day_times(arguments: dict[str, Any], body: str, args: AllDayArgs) -> dict[str, Any]:
    """all_day가 있으면 arguments[body]의 start_time·end_time을 all_day의 날짜로 채운 arguments를 돌려준다

    :raises AllDayTimesGivenError: start_time이나 end_time을 함께 주었다
    :raises AllDayTimezoneRequiredError: timezone이 없다
    :raises InvalidTimezoneError: timezone이 틀렸다
    """
    if args.all_day is None:
        return arguments
    fields = dict(arguments.get(body) or {})
    if "start_time" in fields or "end_time" in fields:
        raise AllDayTimesGivenError()
    if not arguments.get("timezone"):
        raise AllDayTimezoneRequiredError()
    tz = parse_timezone(arguments["timezone"])
    fields["start_time"] = datetime.combine(args.all_day.start_date, _DAY_START, tz).isoformat()
    fields["end_time"] = datetime.combine(args.all_day.last_date, _DAY_END, tz).isoformat()
    return {**arguments, body: fields}
