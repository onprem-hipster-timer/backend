"""
Schedule Domain Exceptions

아키텍처 원칙:
- Domain Exception은 status_code를 포함
- Exception Handler에서 HTTP로 자동 변환
"""
from app.core.error_handlers import DomainException


class ScheduleNotFoundError(DomainException):
    """일정을 찾을 수 없음"""
    status_code = 404
    detail = "Schedule not found"


class InvalidScheduleTimeError(DomainException):
    """잘못된 일정 시간"""
    status_code = 400
    detail = "Invalid schedule time: end_time must be after start_time"


class InvalidRecurrenceRuleError(DomainException):
    """잘못된 반복 규칙"""
    status_code = 400
    detail = "Invalid recurrence rule: RRULE format is invalid"


class InvalidRecurrenceEndError(DomainException):
    """잘못된 반복 종료일"""
    status_code = 400
    detail = "Invalid recurrence end: recurrence_end must be after start_time"


class RecurringScheduleError(DomainException):
    """반복 일정 관련 에러 (반복 일정이 아닌 일정에 반복 일정 작업 시도)"""
    status_code = 400
    detail = "This schedule is not a recurring schedule"


class RecurringScheduleCannotLinkTodoError(DomainException):
    """반복 일정은 시점 마감의 투영이 될 수 없음 — Todo 연결 생성 금지"""
    status_code = 422
    detail = (
        "A recurring schedule cannot be linked to a Todo: a recurring series "
        "cannot be the projection of a point-in-time deadline."
    )


class SourceTodoPolicyRequiredError(DomainException):
    """source-linked 일정의 삭제·반복 전환에는 source Todo 처리 정책이 필수"""
    status_code = 422
    detail = (
        "source_todo_policy is required because this schedule is linked to a Todo. "
        "Choose 'clear_deadline' or 'keep_deadline'."
    )


class ScheduleAlreadyLinkedToTodoError(DomainException):
    """이미 Todo와 연결된 Schedule"""
    status_code = 400
    detail = "This schedule is already linked to a Todo. Cannot create another Todo from it."


class InvalidScheduleTitlePatternError(DomainException):
    """일정 목록의 title 정규식을 DB가 해석하지 못함"""
    status_code = 422
    detail = "Invalid title pattern: it must be a PostgreSQL regular expression"


class ScheduleTitlePatternTimeoutError(DomainException):
    """일정 목록의 title 정규식 검사가 제한 시간을 넘음"""
    status_code = 422
    detail = "The title pattern took too long to match. Use a simpler pattern"
