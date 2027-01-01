"""
알림 서비스

도메인 이벤트 핸들러가 알림을 예약·변경·취소하는 창구. 요청의 세션으로 장부(notification) 행만 바꾸고 commit하지 않는다.
발송은 커밋 뒤에 dispatcher(app/domain/notification/dispatcher.py)가 한다.

schedule과 send_now는 커밋 후 큐에 `{"kick": "notification", "due_at": ...}`를 적재한다. due_at은 이 트랜잭션에서 예약한
시각 중 가장 이른 값이고, 트랜잭션마다 한 번만 나간다. enqueue_after_commit처럼 SAVEPOINT 안에서는 부르지 않는다.

테스트: tests/domain/notification/test_kick.py, tests/domain/notification/test_ledger.py
"""
import logging
from datetime import datetime
from uuid import UUID

from sqlalchemy import event
from sqlmodel import Session

import app.core.config as app_config
from app.crud import notification as crud
from app.crud.push_subscription import get_subscriptions
from app.models.base import utc_now_naive
from app.models.notification import Notification, NotificationKind
from app.shared.uow import enqueue_after_commit

logger = logging.getLogger(__name__)

_EARLIEST_KEY = "notification_earliest_due_at"


def schedule(
        session: Session, *, owner_id: str, kind: NotificationKind, dedupe_key: str, due_at: datetime,
        expires_at: datetime, resource_id: UUID | None = None, payload: dict | None = None,
) -> None:
    """owner_id(받는 사람)에게 due_at에 보낼 알림을 예약한다. 같은 dedupe_key로 다시 부르면 예약을 바꾼다

    - 푸시가 꺼져 있거나 받는 사람에게 구독이 없으면 아무것도 하지 않는다
    - 같은 due_at으로 이미 보냈거나 보내는 중인 알림이면 아무것도 하지 않는다
    """
    if not app_config.settings.push_enabled or not get_subscriptions(session, owner_id):
        return
    row = Notification(
        owner_id=owner_id, kind=kind.value, dedupe_key=dedupe_key, resource_id=resource_id,
        due_at=due_at, expires_at=expires_at, payload=payload,
    )
    saved_id = crud.upsert(session, row)
    if saved_id is None:
        return
    logger.info(
        "notification_%s id=%s kind=%s due_at=%s",
        "scheduled" if saved_id == row.id else "changed", saved_id, row.kind, due_at.isoformat(),
    )
    earliest = min(due_at, session.info.get(_EARLIEST_KEY, due_at))
    session.info[_EARLIEST_KEY] = earliest
    enqueue_after_commit(session, {"kick": "notification", "due_at": earliest}, key="notification.kick")


def send_now(
        session: Session, *, owner_id: str, kind: NotificationKind, dedupe_key: str, expires_at: datetime,
        resource_id: UUID | None = None, payload: dict | None = None,
) -> None:
    """owner_id(받는 사람)에게 커밋 뒤 바로 보낼 알림을 예약한다"""
    schedule(
        session, owner_id=owner_id, kind=kind, dedupe_key=dedupe_key, due_at=utc_now_naive(), expires_at=expires_at,
        resource_id=resource_id, payload=payload,
    )


def cancel(session: Session, *, owner_id: str, dedupe_key: str) -> None:
    """아직 나가지 않은 알림을 지운다. 없으면 아무 일도 없다"""
    notification_id = crud.delete_by_key(session, owner_id, dedupe_key)
    if notification_id is not None:
        logger.info("notification_cancelled id=%s", notification_id)


@event.listens_for(Session, "after_transaction_end")
def _forget_earliest(session: Session, transaction) -> None:
    if transaction.parent is None:
        session.info.pop(_EARLIEST_KEY, None)
