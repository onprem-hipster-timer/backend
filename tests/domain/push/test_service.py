"""구독 서비스의 내부 판정 (app/domain/push/service.py, schema/dto.py, dependencies.py)"""
from datetime import datetime, timedelta

import pytest
from pydantic import ValidationError
from sqlalchemy import func
from sqlmodel import select

import app.core.config as app_config
from app.crud import push_subscription as crud
from app.domain.push.dependencies import get_push_sender, require_push_enabled
from app.domain.push.exceptions import PushDisabledError, PushSubscriptionNotFoundError
from app.domain.push.schema.dto import PushSubscriptionUpsert
from app.domain.push.service import PushService, record_send_result, vapid_key_id
from app.models.push_subscription import PushSubscription
from app.webpush.sender import SendResult, WebPushSender
from tests.webpush.helpers import Device, turn_push_on

NOW = datetime(2027, 1, 1, 12, 0)
DAY = timedelta(days=1)
REJECTED = SendResult("rejected", 403)


@pytest.fixture(autouse=True)
def push_on(monkeypatch):
    turn_push_on(monkeypatch)


def _data(device: Device, **values) -> PushSubscriptionUpsert:
    return PushSubscriptionUpsert(**{
        "endpoint": device.endpoint, "keys": device.keys, "locale": "ko-KR", "timezone": "Asia/Seoul", **values,
    })


def _register(session, user, device: Device, **values) -> PushSubscription:
    return PushService(session, user).register(_data(device, **values), "test-agent")


class TestRegister:
    def test_처음_등록하면_받은_값과_현재_VAPID_키의_식별값을_저장한다(self, test_session, test_user):
        device = Device()

        _register(test_session, test_user, device)

        [saved] = crud.get_subscriptions(test_session, test_user.sub)
        assert (saved.endpoint, saved.p256dh, saved.auth) == (device.endpoint, *device.keys.values())
        assert (saved.locale, saved.timezone, saved.user_agent) == ("ko-KR", "Asia/Seoul", "test-agent")
        assert saved.vapid_key_id == vapid_key_id(app_config.settings.VAPID_PUBLIC_KEY)
        assert (saved.failure_count, saved.first_failure_at, saved.last_success_at) == (0, None, None)

    def test_VAPID_키가_바뀌면_식별값도_바뀐다(self, test_session, test_user, monkeypatch):
        before = _register(test_session, test_user, Device()).vapid_key_id
        turn_push_on(monkeypatch)

        assert _register(test_session, test_user, Device()).vapid_key_id != before

    def test_조회와_생성_사이에_다른_요청이_같은_endpoint를_만들면_그_구독을_내_것으로_바꾼다(
            self, test_session, test_user, other_user, monkeypatch,
    ):
        first, second = Device(), Device()
        existing_id = _register(test_session, other_user, first).id
        lookups = []
        original = crud.get_by_endpoint_for_update

        def miss_once(session, endpoint):
            lookups.append(endpoint)
            return None if len(lookups) == 1 else original(session, endpoint)
        monkeypatch.setattr(crud, "get_by_endpoint_for_update", miss_once)

        subscription = _register(test_session, test_user, second)

        assert subscription.id == existing_id
        assert (subscription.owner_id, subscription.p256dh) == (test_user.sub, second.keys["p256dh"])
        assert test_session.exec(select(func.count()).select_from(PushSubscription)).one() == 1

    def test_긴_user_agent는_512자까지_저장한다(self, test_session, test_user):
        subscription = PushService(test_session, test_user).register(_data(Device()), "a" * 513)

        assert subscription.user_agent == "a" * 512


class TestOwnerScope:
    def test_소유자로_한정한_조회는_다른_사용자의_구독을_돌려주지_않는다(self, test_session, test_user, other_user):
        device = Device()
        _register(test_session, other_user, device)

        assert crud.get_owned_by_endpoint(test_session, device.endpoint, test_user.sub) is None
        assert crud.get_subscriptions(test_session, test_user.sub) == []

    def test_다른_사용자의_구독을_지우려_하면_없는_구독과_같은_오류이고_구독은_남는다(self, test_session, test_user, other_user):
        device = Device()
        _register(test_session, other_user, device)

        with pytest.raises(PushSubscriptionNotFoundError):
            PushService(test_session, test_user).unregister(device.endpoint)
        with pytest.raises(PushSubscriptionNotFoundError):
            PushService(test_session, test_user).unregister("https://push.example.com/send/none")
        assert len(crud.get_subscriptions(test_session, other_user.sub)) == 1


class TestRecordSendResult:
    @pytest.fixture
    def subscription(self, test_session, test_user):
        return _register(test_session, test_user, Device())

    @pytest.fixture
    def record(self, test_session, subscription):
        subscription_id = subscription.id

        def apply(result: SendResult, now: datetime) -> PushSubscription | None:
            record_send_result(test_session, subscription_id, result, now)
            test_session.expire_all()
            return crud.get_subscription_for_update(test_session, subscription_id)
        return apply

    def test_ok면_성공_시각을_남기고_이어진_거절을_지운다(self, record):
        record(REJECTED, NOW)

        saved = record(SendResult("ok", 201), NOW + DAY)

        assert (saved.last_success_at, saved.failure_count, saved.first_failure_at) == (NOW + DAY, 0, None)

    def test_gone이면_바로_지운다(self, record):
        assert record(SendResult("gone", 410), NOW) is None

    def test_retry가_오래_이어져도_바꾸지_않는다(self, record):
        for day in range(10):
            saved = record(SendResult("retry", 503), NOW + day * DAY)

        assert (saved.failure_count, saved.first_failure_at, saved.last_success_at) == (0, None, None)

    def test_rejected면_횟수를_더하고_첫_시각은_그대로_둔다(self, record):
        record(REJECTED, NOW)

        saved = record(REJECTED, NOW + timedelta(hours=1))

        assert (saved.failure_count, saved.first_failure_at) == (2, NOW)

    def test_거절이_3번째여도_첫_거절에서_하루가_넘지_않았으면_남긴다(self, record):
        record(REJECTED, NOW)
        record(REJECTED, NOW)

        assert record(REJECTED, NOW + DAY).failure_count == 3
        assert record(REJECTED, NOW + DAY + timedelta(seconds=1)) is None

    def test_하루가_넘었어도_거절이_2번이면_남기고_3번째에_지운다(self, record):
        record(REJECTED, NOW)

        assert record(REJECTED, NOW + 5 * DAY).failure_count == 2
        assert record(REJECTED, NOW + 5 * DAY) is None

    def test_중간에_성공하면_거절을_처음부터_다시_센다(self, record):
        record(REJECTED, NOW)
        record(REJECTED, NOW)
        record(SendResult("ok", 201), NOW + DAY)

        saved = record(REJECTED, NOW + 2 * DAY)

        assert (saved.failure_count, saved.first_failure_at) == (1, NOW + 2 * DAY)

    def test_보내는_사이에_지워진_구독이면_아무것도_하지_않는다(self, test_session, subscription, record):
        crud.delete_subscription(test_session, subscription)

        for outcome in ("ok", "gone", "retry", "rejected"):
            assert record(SendResult(outcome), NOW) is None


class TestInput:
    @pytest.mark.parametrize("field,value", [
        ("endpoint", "https://push.example.com/" + "a" * 2048),
        ("endpoint", "https://push.example.com/가"),
        ("locale", ""), ("locale", "ko_KR"), ("locale", "a" * 36), ("locale", "ko-\x00"),
        ("timezone", ""), ("timezone", "+09:00"), ("timezone", "Asia/Nowhere"), ("timezone", "../etc"), ("timezone", "Asia"),
        ("keys", {"p256dh": "AAAA", "auth": "MDEyMzQ1Njc4OWFiY2RlZg"}),
        ("keys", {"p256dh": "B" + "A" * 86, "auth": "MDEyMzQ1Njc4OWFiY2RlZg"}),
        ("keys", {"p256dh": Device().keys["p256dh"], "auth": "AAAA"}),
        ("keys", {"p256dh": Device().keys["p256dh"], "auth": "MDEyMzQ1Njc4OWFiY2RlZg\n"}),
        ("keys", {"p256dh": Device().keys["p256dh"]}),
    ], ids=lambda value: value if isinstance(value, str) and len(value) < 20 else "")
    def test_형식이_맞지_않는_값이면_받지_않는다(self, field, value):
        with pytest.raises(ValidationError) as error:
            _data(Device(), **{field: value})
        assert {item["loc"][0] for item in error.value.errors()} == {field}

    def test_패딩이_붙은_Base64_키도_받는다(self):
        device = Device()
        keys = {"p256dh": device.keys["p256dh"] + "=", "auth": device.keys["auth"] + "=="}

        assert _data(device, keys=keys).keys.p256dh == keys["p256dh"]


class TestPushEnabled:
    @pytest.mark.parametrize("name", ["VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"])
    def test_VAPID_값이_하나라도_비면_꺼진_것으로_본다(self, monkeypatch, name):
        require_push_enabled()
        monkeypatch.setattr(app_config.settings, name, "")

        with pytest.raises(PushDisabledError):
            require_push_enabled()

    def test_요청이_끝나면_sender를_닫는다(self):
        dependency = get_push_sender()
        sender = next(dependency)
        assert isinstance(sender, WebPushSender)

        dependency.close()

        assert sender._client.is_closed
