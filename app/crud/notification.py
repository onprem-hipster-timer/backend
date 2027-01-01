"""
Notification CRUD 함수

알림 장부(notification) 데이터 접근 레이어
"""
from datetime import datetime
from uuid import UUID

from sqlalchemy import and_, delete, func, not_, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlmodel import Session, select

from app.models.notification import INSTANT_KINDS, Notification, NotificationStatus

_INSERT = {"sqlite": sqlite.insert, "postgresql": postgresql.insert}
# pending 행을 보낼 수 있게 되는 시각
_READY_AT = func.coalesce(Notification.retry_at, Notification.due_at)


def upsert(session: Session, row: Notification) -> UUID | None:
    """(owner_id, dedupe_key)의 행을 만들거나, 있으면 row의 내용으로 바꾸고 pending으로 돌린다

    저장한 행의 id를 돌려준다 (새로 만들었으면 row.id). 같은 due_at으로 보냈거나 보내는 중인 행이면 그대로 두고
    None을 돌려준다.
    sent_at은 마지막으로 보낸 시각이라 지우지 않는다.
    """
    insert = _INSERT[session.get_bind().dialect.name](Notification).values(row.model_dump())
    changed = ("kind", "resource_id", "due_at", "retry_at", "expires_at", "status", "payload", "attempts",
               "claimed_at", "last_error", "updated_at")
    statement = insert.on_conflict_do_update(
        index_elements=["owner_id", "dedupe_key"],
        set_={name: insert.excluded[name] for name in changed},
        where=not_(and_(
            Notification.status.in_((NotificationStatus.SENDING, NotificationStatus.SENT)),
            Notification.due_at == insert.excluded.due_at,
        )),
    ).returning(Notification.id)
    return session.execute(statement).scalar_one_or_none()


def delete_by_key(session: Session, owner_id: str, dedupe_key: str) -> UUID | None:
    """아직 나가지 않은 행을 지우고 id를 돌려준다. 없으면 None"""
    statement = delete(Notification).where(
        Notification.owner_id == owner_id,
        Notification.dedupe_key == dedupe_key,
        Notification.status.in_((NotificationStatus.PENDING, NotificationStatus.SENDING)),
    ).returning(Notification.id)
    return session.execute(statement).scalar_one_or_none()


def requeue_stuck(session: Session, claimed_before: datetime) -> list[UUID]:
    """claimed_before보다 먼저 잡았는데 아직 sending인 행을 pending으로 되돌린다"""
    statement = update(Notification).where(
        Notification.status == NotificationStatus.SENDING,
        Notification.claimed_at < claimed_before,
    ).values(status=NotificationStatus.PENDING).returning(Notification.id)
    return list(session.execute(statement).scalars())


def skip_expired(session: Session, now: datetime, error: str) -> list[UUID]:
    """expires_at이 된 pending 행을 skipped로 닫는다"""
    statement = update(Notification).where(
        Notification.status == NotificationStatus.PENDING,
        Notification.expires_at <= now,
    ).values(status=NotificationStatus.SKIPPED, last_error=error).returning(Notification.id)
    return list(session.execute(statement).scalars())


def count_overdue(session: Session, ready_before: datetime) -> int:
    """ready_before보다 먼저 보낼 수 있었는데 아직 pending인 행의 수"""
    statement = select(func.count()).select_from(Notification).where(
        Notification.status == NotificationStatus.PENDING, _READY_AT < ready_before,
    )
    return session.exec(statement).one()


def list_due(session: Session, now: datetime, limit: int) -> list[Notification]:
    """보낼 시각이 된 pending 행. 이른 것부터"""
    statement = (
        select(Notification)
        .where(Notification.status == NotificationStatus.PENDING, _READY_AT <= now)
        .order_by(_READY_AT)
        .limit(limit)
    )
    return list(session.exec(statement).all())


def claim(session: Session, notification_id: UUID, seen_due_at: datetime, now: datetime) -> bool:
    """읽었을 때의 due_at 그대로 pending이고 보낼 시각이 됐으면 sending으로 바꾼다. 바꿨으면 True"""
    statement = update(Notification).where(
        Notification.id == notification_id,
        Notification.status == NotificationStatus.PENDING,
        Notification.due_at == seen_due_at,
        _READY_AT <= now,
    ).values(status=NotificationStatus.SENDING, claimed_at=now, attempts=Notification.attempts + 1)
    return session.execute(statement).rowcount == 1


def get_claimed(session: Session, notification_id: UUID, claimed_at: datetime) -> Notification | None:
    """claimed_at에 잡은 행. 그 뒤에 취소했거나 다시 예약했으면 None"""
    statement = select(Notification).where(
        Notification.id == notification_id,
        Notification.status == NotificationStatus.SENDING,
        Notification.claimed_at == claimed_at,
    )
    return session.exec(statement).first()


def finish(
        session: Session, notification_id: UUID, claimed_at: datetime, status: NotificationStatus,
        error: str | None = None, **values: object,
) -> bool:
    """claimed_at에 잡은 행이면 결과를 기록한다. 그 뒤에 취소했거나 다시 예약했으면 두고 False"""
    statement = update(Notification).where(
        Notification.id == notification_id,
        Notification.status == NotificationStatus.SENDING,
        Notification.claimed_at == claimed_at,
    ).values(status=status, last_error=error, **values)
    return session.execute(statement).rowcount == 1


def next_due_at(session: Session) -> datetime | None:
    """남은 pending 행을 보낼 수 있게 되는 가장 이른 시각"""
    return session.exec(select(func.min(_READY_AT)).where(
        Notification.status == NotificationStatus.PENDING,
    )).one()


def count_instant_sent(session: Session, owner_id: str, since: datetime) -> int:
    """owner_id에게 since보다 뒤에 보낸 즉시 알림의 수"""
    statement = select(func.count()).select_from(Notification).where(
        Notification.owner_id == owner_id,
        Notification.kind.in_([kind.value for kind in INSTANT_KINDS]),
        Notification.sent_at > since,
    )
    return session.exec(statement).one()
