"""
알림 발송

run_due가 보낼 시각이 된 장부 행을 하나씩 잡아, 리졸버가 보내기로 한 알림을 받는 사람의 모든 구독으로 보내고 결과를 기록한다.

- 잡은 것(claim)을 커밋한 뒤에 보낸다. 푸시 서버를 기다리는 동안 DB 트랜잭션을 열어 두지 않고, 여러 실행이 겹쳐도 한 곳만 잡는다
- 잡은 뒤에 실행이 끊기거나 예외가 난 행은 sending으로 남고, STUCK_AFTER가 지나면 다음 실행이 pending으로 되돌린다
- 자기 세션을 쓰고 도메인 이벤트를 내지 않는다

테스트: tests/domain/notification/test_run_due.py
"""
import logging
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from uuid import UUID

from sqlmodel import Session

import app.core.config as app_config
from app.crud import notification as crud
from app.crud.push_subscription import get_subscriptions
from app.crud.user_profile import is_dormant
from app.db.session import _session_manager
from app.domain.notification.resolvers import Decision, Reschedule, Send, Skip, resolve
from app.domain.push.service import record_send_result
from app.models.notification import INSTANT_KINDS, Notification, NotificationStatus
from app.models.push_subscription import PushSubscription
from app.webpush.sender import PushMessage, PushSender, SubscriptionInfo, create_push_sender, topic_for

logger = logging.getLogger(__name__)

# 이보다 오래 sending인 행은 보내던 실행이 끊긴 것으로 본다
STUCK_AFTER = timedelta(minutes=2)
MAX_ATTEMPTS = 3
# 일시 오류 뒤 다시 보낼 때까지의 최소 시간. 푸시 서버의 Retry-After가 더 길면 그 시간을 따른다
RETRY_DELAY_SECONDS = 60.0
# 보낼 시각이 이보다 오래 지난 pending 행은 깨우기가 밀린 것으로 보고 수를 로그에 남긴다
OVERDUE_AFTER = timedelta(minutes=5)
INSTANT_WINDOW = timedelta(hours=1)

Clock = Callable[[], datetime]


@dataclass(frozen=True)
class RunResult:
    sent: int
    skipped: int
    failed: int
    next_due_at: datetime | None  # 남은 pending 행을 보낼 수 있게 되는 가장 이른 시각


def run_due(
        now: datetime, *, limit: int = 100, sender_factory: Callable[[], PushSender] = create_push_sender,
) -> RunResult:
    """now까지 보낼 알림을 이른 것부터 limit개까지 처리한다"""
    started = monotonic()

    def clock() -> datetime:
        """now에서 시작해 실행이 걸린 만큼 흐른 시각"""
        return now + timedelta(seconds=monotonic() - started)

    with _session_manager.get_session() as session:
        for notification_id in crud.requeue_stuck(session, now - STUCK_AFTER):
            logger.warning("notification_requeued id=%s", notification_id)
        overdue = crud.count_overdue(session, now - OVERDUE_AFTER)
        expired = crud.skip_expired(session, now, "expired")
        for notification_id in expired:
            logger.info("notification_skipped id=%s reason=expired", notification_id)
        due = [(row.id, row.due_at) for row in crud.list_due(session, now, limit)]
        session.commit()

        outcomes: Counter[NotificationStatus | None] = Counter()
        if due:
            with closing(sender_factory()) as sender:
                for notification_id, due_at in due:
                    outcomes[_process(session, sender, notification_id, due_at, clock)] += 1
        next_due_at = crud.next_due_at(session)

    result = RunResult(
        sent=outcomes[NotificationStatus.SENT],
        skipped=outcomes[NotificationStatus.SKIPPED] + len(expired),
        failed=outcomes[NotificationStatus.FAILED],
        next_due_at=next_due_at,
    )
    logger.info(
        "notification_run overdue=%d sent=%d skipped=%d failed=%d", overdue, result.sent, result.skipped, result.failed,
    )
    return result


def _process(
        session: Session, sender: PushSender, notification_id: UUID, due_at: datetime, clock: Clock,
) -> NotificationStatus | None:
    """행 하나를 잡아 처리하고 새 상태를 돌려준다. 다른 실행이 잡았거나, 바뀌었거나, 처리하다 예외가 나면 None"""
    claimed_at = clock()
    claimed = crud.claim(session, notification_id, due_at, claimed_at)
    session.commit()
    if not claimed:
        return None
    logger.info("notification_claimed id=%s", notification_id)
    try:
        status = _deliver(session, sender, notification_id, claimed_at, clock)
        session.commit()
        return status
    except Exception:
        # 행 하나의 문제로 나머지를 멈추지 않는다
        session.rollback()
        logger.exception("notification_process_failed id=%s", notification_id)
        return None


def _deliver(
        session: Session, sender: PushSender, notification_id: UUID, claimed_at: datetime, clock: Clock,
) -> NotificationStatus | None:
    row = crud.get_claimed(session, notification_id, claimed_at)
    if row is None:
        return None
    attempts = row.attempts
    if attempts > MAX_ATTEMPTS:
        logger.warning("notification_failed id=%s reason=interrupted", notification_id)
        crud.finish(session, notification_id, claimed_at, NotificationStatus.FAILED, "interrupted")
        return NotificationStatus.FAILED

    subscriptions = get_subscriptions(session, row.owner_id)
    decision = _decide(session, row, subscriptions, claimed_at)
    if isinstance(decision, Skip):
        logger.info("notification_skipped id=%s reason=%s", notification_id, decision.reason)
        crud.finish(session, notification_id, claimed_at, NotificationStatus.SKIPPED, decision.reason)
        return NotificationStatus.SKIPPED
    if isinstance(decision, Reschedule):
        logger.info("notification_rescheduled id=%s due_at=%s", notification_id, decision.due_at.isoformat())
        crud.finish(
            session, notification_id, claimed_at, NotificationStatus.PENDING,
            due_at=decision.due_at, expires_at=decision.expires_at, retry_at=None, attempts=attempts - 1,
        )
        return NotificationStatus.PENDING

    expires_at = row.expires_at
    topic = topic_for(row.dedupe_key)
    message = PushMessage(
        title=decision.title,
        body=decision.body,
        url=decision.url,
        tag=topic,
        ttl=min(decision.ttl, int((expires_at - claimed_at).total_seconds())),
        urgency=decision.urgency,
        topic=topic,
    )
    targets = [(s.id, SubscriptionInfo(endpoint=s.endpoint, p256dh=s.p256dh, auth=s.auth)) for s in subscriptions]
    session.commit()

    results = [(subscription_id, sender.send(info, message)) for subscription_id, info in targets]

    at = clock()
    for subscription_id, result in results:
        record_send_result(session, subscription_id, result, at)
    outcomes = {result.outcome for _, result in results}
    statuses = ",".join(str(result.status or result.outcome) for _, result in results)
    if "ok" in outcomes:
        logger.info("notification_sent id=%s statuses=%s", notification_id, statuses)
        crud.finish(session, notification_id, claimed_at, NotificationStatus.SENT, sent_at=at)
        return NotificationStatus.SENT
    delay = max(RETRY_DELAY_SECONDS, *(result.retry_after or 0 for _, result in results))
    if "retry" in outcomes and attempts < MAX_ATTEMPTS and delay < (expires_at - at).total_seconds():
        logger.warning("notification_retry id=%s statuses=%s delay=%d", notification_id, statuses, delay)
        crud.finish(
            session, notification_id, claimed_at, NotificationStatus.PENDING, statuses,
            retry_at=at + timedelta(seconds=delay),
        )
        return NotificationStatus.PENDING
    logger.warning("notification_failed id=%s statuses=%s", notification_id, statuses)
    crud.finish(session, notification_id, claimed_at, NotificationStatus.FAILED, statuses)
    return NotificationStatus.FAILED


def _decide(session: Session, row: Notification, subscriptions: list[PushSubscription], now: datetime) -> Decision:
    """모든 종류에 공통인 확인과 종류별 리졸버의 결정"""
    if now >= row.expires_at:
        return Skip("expired")
    if is_dormant(session, row.owner_id):
        return Skip("recipient_dormant")
    if not subscriptions:
        return Skip("no_subscription")
    decision = resolve(session, row, now)
    if (
            isinstance(decision, Send) and row.kind in INSTANT_KINDS
            and crud.count_instant_sent(session, row.owner_id, now - INSTANT_WINDOW)
            >= app_config.settings.NOTIFICATION_INSTANT_HOURLY_LIMIT
    ):
        return Skip("hourly_limit")
    return decision
