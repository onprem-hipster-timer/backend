"""
Friend Domain Events

상대에게 보내는 알림에 쓴다 (핸들러: app/domain/notification/event_handlers.py).
"""
from dataclasses import dataclass
from uuid import UUID

from app.shared.events import DomainEvent


@dataclass(frozen=True, kw_only=True)
class FriendEvent(DomainEvent):
    """Friend 이벤트 공통 베이스 — event_key에 friendship_id 포함. owner_id는 행위자다"""
    friendship_id: UUID

    def event_key(self) -> tuple:
        return (type(self).__qualname__, str(self.friendship_id))


@dataclass(frozen=True, kw_only=True)
class FriendRequestSent(FriendEvent):
    """친구 요청을 보냄"""


@dataclass(frozen=True, kw_only=True)
class FriendshipAccepted(FriendEvent):
    """친구 요청을 수락함"""
