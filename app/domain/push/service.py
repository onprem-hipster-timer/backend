"""
Push Service

Web Push 구독의 등록·삭제, 시험 전송, 전송 결과에 따른 구독 정리

테스트: tests/domain/push/test_service.py, tests/test_push_subscriptions_e2e.py,
tests/domain/notification/test_timer_finished.py
"""
import hashlib
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

import app.core.config as app_config
from app.core.auth import CurrentUser
from app.crud import push_subscription as crud
from app.domain.notification.timer_finished import schedule_running_timers
from app.domain.push.exceptions import PushSubscriptionNotFoundError
from app.domain.push.schema.dto import PushSubscriptionUpsert
from app.models.base import utc_now_naive
from app.models.push_subscription import PushSubscription
from app.shared.uow import commit_with_events
from app.webpush.sender import PushMessage, PushSender, SendResult, SubscriptionInfo, topic_for

USER_AGENT_MAX_LENGTH = 512
# 거절이 이 횟수 이상, 이 기간을 넘겨 이어지면 구독을 지운다
REJECTED_LIMIT = 3
REJECTED_PERIOD = timedelta(days=1)
TEST_TTL_SECONDS = 600


def vapid_key_id(public_key: str) -> str:
    """VAPID 공개 키의 식별값 (SHA-256의 앞 16자)"""
    return hashlib.sha256(public_key.encode()).hexdigest()[:16]


def record_send_result(session: Session, subscription_id: UUID, result: SendResult, now: datetime) -> None:
    """전송 결과를 구독에 기록하고, 더는 쓸 수 없는 구독을 지운다 (commit 없음)

    - ok: 성공 시각을 남기고 이어진 거절을 지운다
    - gone: 구독을 지운다
    - retry: 바꾸지 않는다
    - rejected: 이어진 거절을 센다. REJECTED_LIMIT번 이상이고 첫 거절에서 REJECTED_PERIOD가 넘게 지났으면 지운다
    """
    if result.outcome == "retry":
        return
    subscription = crud.get_subscription_for_update(session, subscription_id)
    if subscription is None:
        return
    if result.outcome == "gone":
        crud.delete_subscription(session, subscription)
        return
    if result.outcome == "ok":
        subscription.last_success_at = now
        subscription.failure_count = 0
        subscription.first_failure_at = None
    else:
        subscription.failure_count += 1
        subscription.first_failure_at = subscription.first_failure_at or now
        if subscription.failure_count >= REJECTED_LIMIT and now - subscription.first_failure_at > REJECTED_PERIOD:
            crud.delete_subscription(session, subscription)
            return
    session.flush()


class PushService:
    """Push Service - 현재 사용자의 Web Push 구독"""

    def __init__(self, session: Session, current_user: CurrentUser):
        self.session = session
        self.owner_id = current_user.sub

    def register(self, data: PushSubscriptionUpsert, user_agent: str | None) -> PushSubscription:
        """endpoint의 구독을 만들거나 바꾸고, 소유자를 현재 사용자로 둔다

        사용자의 구독이 PUSH_SUBSCRIPTION_LIMIT를 넘으면 가장 오래 등록되지 않은 구독부터 지운다.
        구독이 없는 동안 시작한 타이머에는 종료 알림이 없으므로, 구독을 만들거나 다른 사용자에게서
        넘겨받으면 실행 중인 타이머의 종료 알림을 예약한다.
        """
        settings = app_config.settings
        values = {
            "owner_id": self.owner_id,
            "p256dh": data.keys.p256dh,
            "auth": data.keys.auth,
            "vapid_key_id": vapid_key_id(settings.VAPID_PUBLIC_KEY),
            "timezone": data.timezone.key,
            "user_agent": user_agent[:USER_AGENT_MAX_LENGTH] if user_agent else None,
            "last_seen_at": utc_now_naive(),
        }
        subscription = crud.get_by_endpoint_for_update(self.session, data.endpoint)
        is_new_to_owner = subscription is None or subscription.owner_id != self.owner_id
        if subscription is None:
            subscription = self._create(data, values)
        subscription.sqlmodel_update(data.model_dump(), update=values)
        self.session.flush()
        for stale in crud.get_subscriptions(self.session, self.owner_id)[settings.PUSH_SUBSCRIPTION_LIMIT:]:
            crud.delete_subscription(self.session, stale)
        if is_new_to_owner:
            schedule_running_timers(self.session, self.owner_id)
        return subscription

    def _create(self, data: PushSubscriptionUpsert, values: dict) -> PushSubscription:
        """구독을 만든다. 같은 endpoint의 다른 요청이 먼저 만들었으면 그 구독을 돌려준다"""
        # 앞서 쌓인 변경은 SAVEPOINT 밖에서 먼저 flush해, 그 변경의 IntegrityError를 여기서 삼키지 않는다
        self.session.flush()
        try:
            with self.session.begin_nested():
                return crud.create_subscription(self.session, PushSubscription.model_validate(data, update=values))
        except IntegrityError:
            existing = crud.get_by_endpoint_for_update(self.session, data.endpoint)
            if existing is None:
                raise
            return existing

    def unregister(self, endpoint: str) -> None:
        """endpoint의 내 구독을 지운다. 없으면 404"""
        subscription = crud.get_owned_by_endpoint(self.session, endpoint, self.owner_id)
        if subscription is None:
            raise PushSubscriptionNotFoundError()
        crud.delete_subscription(self.session, subscription)

    def send_test(self, sender: PushSender) -> list[SendResult]:
        """내 모든 구독으로 시험 알림을 보내고 결과를 기록한다

        푸시 서버를 기다리는 동안 DB 연결을 쥐지 않게, 구독을 읽은 뒤 커밋하고 보낸다.
        """
        targets = [
            (s.id, SubscriptionInfo(endpoint=s.endpoint, p256dh=s.p256dh, auth=s.auth))
            for s in crud.get_subscriptions(self.session, self.owner_id)
        ]
        commit_with_events(self.session)
        message = PushMessage(
            title="시험 알림",
            body="이 기기에서 알림을 받을 수 있습니다.",
            url=app_config.settings.APP_BASE_URL,
            tag="push-test",
            ttl=TEST_TTL_SECONDS,
            urgency="normal",
            topic=topic_for("push-test"),
        )
        results = [(subscription_id, sender.send(info, message)) for subscription_id, info in targets]
        now = utc_now_naive()
        for subscription_id, result in results:
            record_send_result(self.session, subscription_id, result, now)
        return [result for _, result in results]
