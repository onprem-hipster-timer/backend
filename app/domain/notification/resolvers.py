"""
알림 리졸버

알림 종류마다 하나. 보내기 직전에 원본을 다시 읽어 지금 보낼지와 문구를 정한다. 받는 사람의 휴면 여부, 구독, 시간당 상한처럼
모든 종류에 공통인 확인은 dispatcher가 한다.

테스트: tests/domain/notification/test_resolvers.py
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlmodel import Session

import app.core.config as app_config
from app.crud import user_profile as profile_crud
from app.crud.friendship import get_friendship
from app.crud.timer import get_timer_by_id
from app.domain.timer.expiry import end_reference_time
from app.models.friendship import FriendshipStatus
from app.models.notification import Notification, NotificationKind


@dataclass(frozen=True)
class Send:
    """지금 보낸다"""
    title: str
    body: str
    url: str  # 알림을 눌렀을 때 열 절대 주소
    ttl: int  # 푸시 서버가 오프라인인 기기를 기다리는 최대 시간(초). expires_at을 넘으면 dispatcher가 줄인다
    urgency: Literal["very-low", "low", "normal", "high"] = "normal"


@dataclass(frozen=True)
class Skip:
    """보내지 않는다"""
    reason: str


@dataclass(frozen=True)
class Reschedule:
    """due_at으로 미루고 유효 시간을 expires_at까지로 바꾼다"""
    due_at: datetime
    expires_at: datetime


Decision = Send | Skip | Reschedule
Resolver = Callable[[Session, Notification, datetime], Decision]

RESOLVERS: dict[str, Resolver] = {}

FRIEND_TTL_SECONDS = 24 * 60 * 60
# 종료 알림은 종료 기준 시각부터 이 시간 안에만 보낸다
TIMER_FINISHED_VALID_FOR = timedelta(minutes=10)


def resolver(kind: NotificationKind) -> Callable[[Resolver], Resolver]:
    """종류의 리졸버 등록 데코레이터 — @resolver(NotificationKind.FRIEND_REQUEST)"""

    def decorator(fn: Resolver) -> Resolver:
        RESOLVERS[kind.value] = fn
        return fn

    return decorator


def resolve(session: Session, notification: Notification, now: datetime) -> Decision:
    """종류의 리졸버에게 묻는다. 리졸버가 없는 종류는 보내지 않는다"""
    fn = RESOLVERS.get(notification.kind)
    return fn(session, notification, now) if fn else Skip("unknown_kind")


@resolver(NotificationKind.FRIEND_REQUEST)
def resolve_friend_request(session: Session, notification: Notification, now: datetime) -> Decision:
    """아직 대기 중인 요청이면 요청받은 사람에게 보낸다"""
    friendship = get_friendship(session, notification.resource_id)
    if friendship is None or friendship.status != FriendshipStatus.PENDING:
        return Skip("request_not_pending")
    if profile_crud.is_dormant(session, friendship.requester_id):
        return Skip("requester_dormant")
    name = _display_name(session, friendship.requester_id)
    return _friend_message("친구 요청을 받았어요", f"{name}님이 친구 요청을 보냈어요." if name else "누가 보냈는지 확인해 보세요.")


@resolver(NotificationKind.FRIEND_ACCEPTED)
def resolve_friend_accepted(session: Session, notification: Notification, now: datetime) -> Decision:
    """아직 친구면 요청을 보낸 사람에게 보낸다"""
    friendship = get_friendship(session, notification.resource_id)
    if friendship is None or friendship.status != FriendshipStatus.ACCEPTED:
        return Skip("not_friends")
    if profile_crud.is_dormant(session, friendship.addressee_id):
        return Skip("accepter_dormant")
    name = _display_name(session, friendship.addressee_id)
    return _friend_message("새 친구가 생겼어요", f"{name}님이 친구 요청을 수락했어요." if name else "보낸 친구 요청을 상대가 수락했어요.")


@resolver(NotificationKind.TIMER_FINISHED)
def resolve_timer_finished(session: Session, notification: Notification, now: datetime) -> Decision:
    """종료 기준 시각이 됐으면 보내고, 아직이면 그 시각으로 미룬다. 타이머 행은 바꾸지 않는다"""
    timer = get_timer_by_id(session, notification.resource_id)
    ends_at = end_reference_time(timer)
    if ends_at is None:
        return Skip("timer_stopped")
    if ends_at > now:
        return Reschedule(ends_at, ends_at + TIMER_FINISHED_VALID_FOR)
    duration = _duration(timer.allocated_duration)
    return Send(
        title="집중 시간이 끝났어요",
        body=f"{timer.title} · {duration}" if timer.title else f"{duration} 타이머가 끝났어요.",
        url=app_config.settings.APP_BASE_URL,
        ttl=int(TIMER_FINISHED_VALID_FOR.total_seconds()),
        urgency="high",
    )


def _duration(seconds: int) -> str:
    """초를 "25분", "1분 30초", "45초"로"""
    minutes, rest = divmod(seconds, 60)
    if not minutes:
        return f"{rest}초"
    return f"{minutes}분 {rest}초" if rest else f"{minutes}분"


def _display_name(session: Session, sub: str) -> str | None:
    profile = profile_crud.get_by_sub(session, sub)
    return profile.display_name if profile else None


def _friend_message(title: str, body: str) -> Send:
    return Send(title=title, body=body, url=app_config.settings.APP_BASE_URL, ttl=FRIEND_TTL_SECONDS)
