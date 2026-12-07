"""
MCP 일정 도구의 예외. REST의 도메인 예외처럼 status_code와 detail로 도구 오류가 된다 (app/mcp/common/tool.py)
"""
from app.core.error_handlers import DomainException


class AllDayTimezoneRequiredError(DomainException):
    status_code = 400
    detail = "timezone is required with all_day"


class AllDayTimesGivenError(DomainException):
    status_code = 400
    detail = "Give either all_day or start_time and end_time"
