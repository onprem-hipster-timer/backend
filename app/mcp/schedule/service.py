"""
MCP 일정 도구의 종일 일정 (all_day)

all_day의 날짜로 일정의 시작·종료 시각을 채운다. 시작은 그 날짜 00:00, 종료는 마지막 날짜 23:59이고,
시각은 도구의 timezone 인자로 정한다. 앱이 종일 일정으로 보여 주는 시각과 같다 (frontend schedule_formatters.dart isAllDay)

테스트: tests/mcp/test_all_day.py
"""
from datetime import date, datetime, time
from typing import Any

from pydantic import Field

from app.core.base_model import CustomModel
from app.domain.dateutil.exceptions import InvalidTimezoneError
from app.domain.dateutil.service import parse_timezone
from app.mcp.common.tool import ArgumentError

_DAY_START = time(0, 0)
_DAY_END = time(23, 59)


class AllDay(CustomModel):
    start_date: date = Field(description="First day (YYYY-MM-DD).")
    end_date: date | None = Field(None, description="Last day (YYYY-MM-DD). The start date when omitted.")


class AllDayArgs(CustomModel):
    all_day: AllDay | None = Field(
        None,
        description=(
            "Make an all-day schedule: the server sets start_time to 00:00 of start_date and end_time to 23:59 of "
            "end_date in the timezone argument, which is then required. Do not give start_time or end_time with it."
        ),
    )


def fill_all_day_times(arguments: dict[str, Any], body: str, args: AllDayArgs) -> dict[str, Any]:
    """all_day가 있으면 arguments[body]의 start_time·end_time을 all_day의 날짜로 채운 arguments를 돌려준다

    timezone이 없거나 틀렸거나, start_time·end_time을 함께 주었거나, 종료일이 시작일보다 빠르면 ArgumentError
    """
    if args.all_day is None:
        return arguments
    fields = dict(arguments.get(body) or {})
    given = [name for name in ("start_time", "end_time") if name in fields]
    if given:
        raise ArgumentError([
            {"type": "value_error", "loc": [body, name], "msg": "Give either all_day or start_time and end_time"}
            for name in given
        ])
    if not arguments.get("timezone"):
        raise ArgumentError([{"type": "missing", "loc": ["timezone"], "msg": "Field required with all_day"}])
    try:
        tz = parse_timezone(arguments["timezone"])
    except InvalidTimezoneError as e:
        raise ArgumentError([{"type": "value_error", "loc": ["timezone"], "msg": e.detail}])
    start_date = args.all_day.start_date
    end_date = args.all_day.end_date or start_date
    if end_date < start_date:
        raise ArgumentError([
            {"type": "value_error", "loc": ["all_day", "end_date"], "msg": "end_date is before start_date"},
        ])
    fields["start_time"] = datetime.combine(start_date, _DAY_START, tz).isoformat()
    fields["end_time"] = datetime.combine(end_date, _DAY_END, tz).isoformat()
    return {**arguments, body: fields}
