"""
도메인 이벤트를 받아 알림을 예약하는 핸들러.

알림 행의 주인은 행위자가 아니라 받는 사람이다. 받는 사람은 이벤트가 아니라 도메인 행에서 읽는다.
커밋 전에 돌므로 장부 행만 바꾸고, 발송은 커밋 뒤에 dispatcher가 한다.

테스트: tests/test_friend_notifications_e2e.py, tests/domain/notification/test_timer_finished.py
"""
from datetime import timedelta

from sqlmodel import Session

from app.crud.friendship import get_friendship
from app.domain.friend.events import FriendRequestSent, FriendshipAccepted
from app.domain.notification.service import send_now
from app.domain.notification.timer_finished import sync_timer_finished
from app.domain.timer.events import TimerCancelled, TimerCompleted, TimerExpiryChanged
from app.models.base import utc_now_naive
from app.models.notification import NotificationKind
from app.shared.messagebus import register

FRIEND_VALID_FOR = timedelta(hours=24)


@register(FriendRequestSent)
def notify_addressee_of_request(event: FriendRequestSent, session: Session) -> None:
    """친구 요청 → 요청받은 사람에게 알림"""
    friendship = get_friendship(session, event.friendship_id)
    send_now(
        session,
        owner_id=friendship.addressee_id,
        kind=NotificationKind.FRIEND_REQUEST,
        dedupe_key=f"friend:{friendship.id}:request",
        expires_at=utc_now_naive() + FRIEND_VALID_FOR,
        resource_id=friendship.id,
    )


@register(FriendshipAccepted)
def notify_requester_of_acceptance(event: FriendshipAccepted, session: Session) -> None:
    """친구 수락 → 요청을 보낸 사람에게 알림"""
    friendship = get_friendship(session, event.friendship_id)
    send_now(
        session,
        owner_id=friendship.requester_id,
        kind=NotificationKind.FRIEND_ACCEPTED,
        dedupe_key=f"friend:{friendship.id}:accepted",
        expires_at=utc_now_naive() + FRIEND_VALID_FOR,
        resource_id=friendship.id,
    )


@register(TimerExpiryChanged)
@register(TimerCompleted)
@register(TimerCancelled)
def sync_notification_of_changed_timer(
        event: TimerExpiryChanged | TimerCompleted | TimerCancelled, session: Session,
) -> None:
    """타이머가 바뀜 → 소유자의 종료 알림을 현재 타이머에 맞춰 예약하거나 취소"""
    sync_timer_finished(session, owner_id=event.owner_id, timer_id=event.timer_id)
