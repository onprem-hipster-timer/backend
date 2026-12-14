"""
Todo Domain Events

payload는 식별자만 담고, 수신 핸들러가 같은 트랜잭션에서 현재 상태를
조회해 투영한다. 예외적으로 dispatch 시점에 원본이 사라지는 사실만
스냅샷으로 운반한다.
"""
from dataclasses import dataclass
from typing import Optional, Tuple
from uuid import UUID

from app.domain.timer.enums import LinkedTimerPolicy
from app.domain.todo.enums import LinkedSchedulePolicy, TodoStatus
from app.shared.events import DomainEvent


@dataclass(frozen=True, kw_only=True)
class TodoEvent(DomainEvent):
    """Todo 이벤트 공통 베이스 — event_key에 todo_id 포함"""
    todo_id: UUID

    def event_key(self) -> tuple:
        return (type(self).__qualname__, str(self.todo_id))


@dataclass(frozen=True, kw_only=True)
class TodoDeadlineSet(TodoEvent):
    """deadline이 새로 설정됨 (생성 시 포함)"""


@dataclass(frozen=True, kw_only=True)
class TodoDeadlineChanged(TodoEvent):
    """deadline 값이 변경됨"""


@dataclass(frozen=True, kw_only=True)
class TodoDeadlineRemoved(TodoEvent):
    """
    deadline이 제거됨

    :param policy: 클라이언트가 명시한 연결 투영 처리 정책
    """
    policy: LinkedSchedulePolicy


@dataclass(frozen=True, kw_only=True)
class TodoLinkedToSchedule(TodoEvent):
    """
    Todo를 기존 일정에 연결함 (생성 시 포함). 연결 대상의 검증과 잠금은 발행 전에 끝난다

    :param schedule_id: 이 Todo의 투영이 될 일정
    :param policy: 이 Todo에 연결돼 있던 다른 일정의 처리 정책. 그런 일정이 없으면 None일 수 있다
    """
    schedule_id: UUID
    policy: Optional[LinkedSchedulePolicy] = None


@dataclass(frozen=True, kw_only=True)
class TodoContentChanged(TodoEvent):
    """제목·설명이 변경됨"""


@dataclass(frozen=True, kw_only=True)
class TodoTagsChanged(TodoEvent):
    """태그가 변경됨"""


@dataclass(frozen=True, kw_only=True)
class TodoStatusChanged(TodoEvent):
    """
    status가 바뀜 (연동 플래그 UNSCHEDULED↔SCHEDULED의 자동 전이 포함)

    :param status: 바뀐 status
    """
    status: TodoStatus


@dataclass(frozen=True, kw_only=True)
class TodoDeleted(TodoEvent):
    """
    Todo가 삭제됨

    :param linked_schedule_ids: 삭제 직전 스냅샷한 연결 Schedule ID.
        `Schedule.source_todo_id`가 `ondelete=SET NULL`이라 삭제 flush
        후에는 조회할 수 없어 이벤트가 사실로서 운반한다.
    :param policy: 클라이언트가 명시한 연결 투영 처리 정책. 연결 투영이 없으면 None일 수 있다
    :param linked_timer_ids: 삭제 직전 스냅샷한 연결 타이머 ID
        (`TimerSession.todo_id`도 `ondelete=SET NULL`)
    :param linked_timer_policy: 클라이언트가 명시한 연결 타이머 처리 정책
    """
    linked_schedule_ids: Tuple[UUID, ...]
    policy: Optional[LinkedSchedulePolicy]
    linked_timer_ids: Tuple[UUID, ...]
    linked_timer_policy: Optional[LinkedTimerPolicy] = None
