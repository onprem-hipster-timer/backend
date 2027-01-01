"""
Notification 모델 (알림 장부)

알림 하나가 한 행이다. 보낼 시각(due_at)이 되면 dispatcher가 잡아서 받는 사람의 모든 Web Push 구독으로 보내고 결과를 남긴다.
"""
from enum import Enum
from uuid import UUID

from pydantic import NaiveDatetime
from sqlalchemy import JSON, Column, Enum as SQLEnum, Index, UniqueConstraint
from sqlmodel import Field

from app.models.base import TimestampMixin, UUIDBase


class NotificationKind(str, Enum):
    """알림 종류"""
    FRIEND_REQUEST = "friend.request"  # 친구 요청을 받음
    FRIEND_ACCEPTED = "friend.accepted"  # 보낸 친구 요청이 수락됨
    TIMER_FINISHED = "timer.finished"  # 내 타이머의 시간이 끝남


# 사건이 일어난 즉시 보내는 종류. 받는 사람마다 시간당 NOTIFICATION_INSTANT_HOURLY_LIMIT개까지 보낸다
INSTANT_KINDS = frozenset({NotificationKind.FRIEND_REQUEST, NotificationKind.FRIEND_ACCEPTED})


class NotificationStatus(str, Enum):
    """알림 상태"""
    PENDING = "pending"  # due_at을 기다림
    SENDING = "sending"  # dispatcher가 잡음
    SENT = "sent"  # 푸시 서버가 하나 이상 접수함
    SKIPPED = "skipped"  # 보내지 않기로 함
    FAILED = "failed"  # 보내지 못했고 다시 시도하지 않음


class Notification(UUIDBase, TimestampMixin, table=True):
    """알림 (받는 사람과 dedupe_key마다 한 행)"""
    __tablename__ = "notification"

    owner_id: str  # 받는 사람 (OIDC sub claim)
    kind: str  # NotificationKind의 값. 다른 버전이 넣은 종류의 행도 읽을 수 있게 문자열로 둔다
    dedupe_key: str  # 알림 하나의 고정 키
    resource_id: UUID | None = Field(default=None, nullable=True)  # 리졸버가 다시 읽을 원본의 id
    due_at: NaiveDatetime  # 보낼 시각(UTC)
    retry_at: NaiveDatetime | None = Field(default=None, nullable=True)  # 일시 오류 뒤 다시 보낼 시각(UTC). due_at보다 뒤다
    expires_at: NaiveDatetime  # 이 시각(UTC)부터는 보내지 않는다
    status: NotificationStatus = Field(
        default=NotificationStatus.PENDING,
        sa_column=Column(
            SQLEnum(NotificationStatus, native_enum=False, values_callable=lambda x: [e.value for e in x]),
            nullable=False,
        ),
    )
    # 원본에서 다시 읽을 수 없는 값
    payload: dict | None = Field(default=None, sa_column=Column(JSON(none_as_null=True), nullable=True))
    attempts: int = Field(default=0)  # 예약한 뒤 보내려고 잡은 횟수
    claimed_at: NaiveDatetime | None = Field(default=None, nullable=True)  # 마지막으로 잡은 시각(UTC)
    sent_at: NaiveDatetime | None = Field(default=None, nullable=True)  # 마지막으로 보낸 시각(UTC)
    last_error: str | None = Field(default=None, nullable=True)  # 보내지 않았거나 보내지 못한 이유

    __table_args__ = (
        UniqueConstraint("owner_id", "dedupe_key", name="uq_notification_owner_dedupe_key"),
        Index("ix_notification_status_due_at", "status", "due_at"),
    )
