"""
알림 리졸버

알림 종류마다 하나. 보내기 직전에 원본을 다시 읽어 지금 보낼지와 문구를 정한다. 받는 사람의 휴면 여부, 구독, 시간당 상한처럼
모든 종류에 공통인 확인은 dispatcher가 한다.

테스트: tests/domain/notification/test_resolvers.py
"""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlmodel import Session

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
    """due_at으로 미룬다"""
    due_at: datetime


Decision = Send | Skip | Reschedule
Resolver = Callable[[Session, Notification, datetime], Decision]

RESOLVERS: dict[str, Resolver] = {}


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
