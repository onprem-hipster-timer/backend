"""
Timer Domain Events

연결 Todo의 상태 전파(핸들러: app/domain/todo/event_handlers.py)와 종료 알림(핸들러:
app/domain/notification/event_handlers.py)에 쓴다.
"""
from dataclasses import dataclass
from typing import Optional
from uuid import UUID

from app.shared.events import DomainEvent


@dataclass(frozen=True, kw_only=True)
class TimerEvent(DomainEvent):
    """
    Timer 이벤트 공통 베이스 — event_key에 timer_id 포함

    :param todo_id: 연결 Todo ID. 연결이 없으면 None
    """
    timer_id: UUID
    todo_id: Optional[UUID]

    def event_key(self) -> tuple:
        return (type(self).__qualname__, str(self.timer_id))


@dataclass(frozen=True, kw_only=True)
class TimerCompleted(TimerEvent):
    """타이머가 완료됨 (COMPLETED)"""


@dataclass(frozen=True, kw_only=True)
class TimerCancelled(TimerEvent):
    """타이머가 취소됨 (CANCELLED)"""


@dataclass(frozen=True, kw_only=True)
class TimerExpiryChanged(DomainEvent):
    """
    종료 기준 시각이 바뀌었을 수 있음 (타이머 생성·일시정지·재개·수정·삭제)

    새 시각은 담지 않는다. 핸들러가 현재 행에서 구한다 (app/domain/timer/expiry.py end_reference_time).
    """
    timer_id: UUID

    def event_key(self) -> tuple:
        return (type(self).__qualname__, str(self.timer_id))
