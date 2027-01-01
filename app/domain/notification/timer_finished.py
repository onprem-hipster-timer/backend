"""
타이머 종료 알림의 예약

타이머마다 알림 하나(`timer:{timer_id}:finished`)를 종료 기준 시각(app/domain/timer/expiry.py end_reference_time)에 맞춘다.
타이머가 바뀌었을 때(event_handlers.py)와 구독을 만들었을 때(app/domain/push/service.py) 쓴다.

테스트: tests/domain/notification/test_timer_finished.py
"""
from uuid import UUID

from sqlmodel import Session

from app.core.constants import TimerStatus
from app.crud import timer as timer_crud
from app.domain.notification.resolvers import TIMER_FINISHED_VALID_FOR
from app.domain.notification.service import cancel, schedule
from app.domain.timer.expiry import end_reference_time
from app.models.base import utc_now_naive
from app.models.notification import NotificationKind


def sync_timer_finished(session: Session, *, owner_id: str, timer_id: UUID) -> None:
    """타이머의 현재 행에 종료 기준 시각이 있으면 그 시각으로 예약하고, 없으면 취소한다

    :param owner_id: 타이머 소유자. 삭제된 타이머의 알림을 찾을 때 쓴다
    """
    dedupe_key = f"timer:{timer_id}:finished"
    timer = timer_crud.get_timer_by_id(session, timer_id)
    ends_at = end_reference_time(timer)
    if ends_at is None:
        cancel(session, owner_id=owner_id, dedupe_key=dedupe_key)
        return
    schedule(
        session,
        owner_id=timer.owner_id,
        kind=NotificationKind.TIMER_FINISHED,
        dedupe_key=dedupe_key,
        due_at=ends_at,
        expires_at=ends_at + TIMER_FINISHED_VALID_FOR,
        resource_id=timer_id,
    )


def schedule_running_timers(session: Session, owner_id: str) -> None:
    """소유자의 타이머 가운데 아직 끝나지 않은 것의 종료 알림을 예약한다"""
    now = utc_now_naive()
    for timer in timer_crud.get_all_timers(session, owner_id, status=[TimerStatus.RUNNING.value]):
        ends_at = end_reference_time(timer)
        if ends_at is not None and ends_at > now:
            sync_timer_finished(session, owner_id=owner_id, timer_id=timer.id)
