"""
MCP 일정 도구의 계산 (종일 일정, 목록의 결과 모양)

- 종일 일정은 첫날 00:00부터 마지막 날 23:59까지다. 앱이 종일 일정으로 보여 주는 시각과 같다
  (frontend schedule_formatters.dart isAllDay)
- 목록(list_schedules)의 항목에는 created_at을 두지 않는다. 그 밖에는 compact (app/mcp/common/service.py)

테스트: tests/mcp/test_all_day.py, tests/mcp/test_results.py
"""
from datetime import date, datetime, time, tzinfo

from app.domain.schedule.schema.dto import ScheduleUpdate
from app.mcp.common.dto import PageArgs
from app.mcp.common.page import page

_DAY_START = time(0, 0)
_DAY_END = time(23, 59)


def all_day_range(start_date: date, end_date: date | None, tz: tzinfo) -> ScheduleUpdate:
    """start_time·end_time만 담은 ScheduleUpdate. tz 시각으로 start_date 00:00부터 end_date(없으면 start_date) 23:59까지"""
    return ScheduleUpdate(
        start_time=datetime.combine(start_date, _DAY_START, tz),
        end_time=datetime.combine(end_date or start_date, _DAY_END, tz),
    )


def schedule_page(items: list, args: PageArgs) -> dict:
    """일정 목록"""
    return page([{k: v for k, v in schedule.items() if k != "created_at"} for schedule in items], args)
