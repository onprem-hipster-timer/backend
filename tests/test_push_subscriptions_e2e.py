"""
Web Push 구독 API E2E 테스트 (/v1/push)

푸시 서버로 보내는 부분은 FakePushSender로 바꾼다. 실제 전송은 tests/webpush/test_sender.py에서 확인한다.
"""
from datetime import timedelta

import pytest
from sqlmodel import Session, select

import app.core.config as app_config
from app.core.auth import oidc_client
from app.crud.account_deletion import delete_user_data
from app.db.session import _session_manager
from app.domain.push.dependencies import get_push_sender
from app.main import app
from app.models.base import utc_now_naive
from app.models.push_subscription import PushSubscription
from app.webpush.sender import SendResult
from tests.domain.guest.conftest import AUDIENCE, ISSUER, Tokens, _settings_objects
from tests.webpush.helpers import Device, FakePushSender, turn_push_on

SUBSCRIPTIONS = "/v1/push/subscriptions"

pytestmark = pytest.mark.e2e


def _device(name: str) -> Device:
    return Device(f"https://push.example.com/send/{name}")


def _body(device: Device, **values) -> dict:
    return {"endpoint": device.endpoint, "keys": device.keys, "locale": "ko-KR", "timezone": "Asia/Seoul", **values}


def _put(client, device: Device, **values) -> None:
    response = client.put(SUBSCRIPTIONS, json=_body(device, **values))
    assert response.status_code == 204, response.text


def _delete(client, endpoint: str):
    """본문이 있는 DELETE (TestClient.delete는 본문을 받지 않는다)"""
    client._set_user_override()
    return client._client.request("DELETE", SUBSCRIPTIONS, json={"endpoint": endpoint})


def _rows() -> dict[str, PushSubscription]:
    """endpoint의 마지막 부분 → 저장된 구독"""
    with Session(_session_manager.engine, expire_on_commit=False) as session:
        return {row.endpoint.rsplit("/", 1)[1]: row for row in session.exec(select(PushSubscription)).all()}


def _change(name: str, **values) -> None:
    with Session(_session_manager.engine) as session:
        row = session.exec(select(PushSubscription).where(PushSubscription.endpoint == _device(name).endpoint)).one()
        row.sqlmodel_update(values)
        session.commit()


@pytest.fixture
def users(multi_user_e2e, monkeypatch):
    turn_push_on(monkeypatch)
    return multi_user_e2e


@pytest.fixture
def client(users):
    return users.as_user("user-a")


@pytest.fixture
def sender():
    fake = FakePushSender()
    app.dependency_overrides[get_push_sender] = lambda: fake
    yield fake
    del app.dependency_overrides[get_push_sender]


class TestConfig:
    def test_VAPID_설정이_있으면_공개_키를_알린다(self, client):
        assert client.get("/v1/push/config").json() == {
            "enabled": True, "vapid_public_key": app_config.settings.VAPID_PUBLIC_KEY,
        }

    def test_VAPID_설정이_하나라도_없으면_꺼져_있고_등록과_시험_전송은_404다(self, client, monkeypatch):
        monkeypatch.setattr(app_config.settings, "VAPID_SUBJECT", "")

        assert client.get("/v1/push/config").json() == {"enabled": False, "vapid_public_key": None}
        assert client.put(SUBSCRIPTIONS, json=_body(_device("a"))).status_code == 404
        assert client.post("/v1/push/test").status_code == 404
        assert _rows() == {}

    def test_푸시를_꺼도_등록했던_구독은_지울_수_있다(self, client, monkeypatch):
        _put(client, _device("a"))
        monkeypatch.setattr(app_config.settings, "VAPID_SUBJECT", "")

        assert _delete(client, _device("a").endpoint).status_code == 204
        assert _rows() == {}


class TestRegister:
    def test_등록하면_내_구독으로_저장된다(self, client):
        before = utc_now_naive()
        response = client.put(SUBSCRIPTIONS, json=_body(_device("a")), headers={"User-Agent": "Phone"})

        assert response.status_code == 204
        row = _rows()["a"]
        assert (row.owner_id, row.timezone, row.user_agent) == ("user-a", "Asia/Seoul", "Phone")
        assert before <= row.last_seen_at <= utc_now_naive()

    def test_같은_endpoint를_다시_등록하면_행을_늘리지_않고_값과_등록_시각을_바꾼다(self, client):
        _put(client, _device("a"))
        _change("a", last_seen_at=utc_now_naive() - timedelta(days=30), failure_count=2)
        before = _rows()["a"]
        again = _device("a")

        _put(client, again, locale="en-US", timezone="America/New_York")

        rows = _rows()
        assert list(rows) == ["a"]
        after = rows["a"]
        assert (after.id, after.created_at, after.failure_count) == (before.id, before.created_at, 2)
        assert (after.p256dh, after.locale, after.timezone) == (again.keys["p256dh"], "en-US", "America/New_York")
        assert after.last_seen_at - before.last_seen_at > timedelta(days=29)

    def test_다른_사용자가_같은_endpoint를_등록하면_소유자가_바뀌고_앞_사용자에게는_보내지_않는다(self, users, sender):
        a, b = users.as_user("user-a"), users.as_user("user-b")
        _put(a, _device("shared"))

        _put(b, _device("shared"))

        assert {name: row.owner_id for name, row in _rows().items()} == {"shared": "user-b"}
        assert a.post("/v1/push/test").json() == {"results": []}
        assert len(b.post("/v1/push/test").json()["results"]) == 1

    @pytest.mark.parametrize("endpoint", [
        "http://push.example.com/send/a",
        "https://other.example.com/send/a",
        "https://push.example.com:8443/send/a",
        "https://user@push.example.com/send/a",
        "",
    ])
    def test_허용한_호스트의_https_주소가_아니면_422이고_저장하지_않는다(self, client, endpoint):
        response = client.put(SUBSCRIPTIONS, json=_body(_device("a"), endpoint=endpoint))

        assert response.status_code == 422
        assert _rows() == {}

    def test_와일드카드로_허용한_호스트의_하위_주소를_받는다(self, client):
        _put(client, Device("https://web.push.example.net/a"))

        assert list(_rows()) == ["a"]


class TestLimit:
    @pytest.fixture(autouse=True)
    def limit(self, users, monkeypatch):
        monkeypatch.setattr(app_config.settings, "PUSH_SUBSCRIPTION_LIMIT", 3)

    def test_상한까지는_모두_남고_넘으면_가장_오래_등록되지_않은_구독을_지운다(self, client):
        for name in ("a", "b", "c"):
            _put(client, _device(name))
        assert set(_rows()) == {"a", "b", "c"}
        _put(client, _device("a"))

        _put(client, _device("d"))

        assert set(_rows()) == {"a", "c", "d"}

    def test_상한은_사용자마다_따로_센다(self, users):
        for name in ("a", "b", "c"):
            _put(users.as_user("user-a"), _device(name))

        _put(users.as_user("user-b"), _device("d"))

        assert set(_rows()) == {"a", "b", "c", "d"}

    def test_다른_사용자의_endpoint를_넘겨받아도_상한을_지킨다(self, users):
        a, b = users.as_user("user-a"), users.as_user("user-b")
        _put(b, _device("shared"))
        for name in ("a", "b", "c"):
            _put(a, _device(name))

        _put(a, _device("shared"))

        assert {name: row.owner_id for name, row in _rows().items()} == dict.fromkeys(("b", "c", "shared"), "user-a")


class TestUnregister:
    def test_내_구독을_지우면_그_구독만_사라지고_다시_지우면_404다(self, client):
        _put(client, _device("a"))
        _put(client, _device("b"))

        assert _delete(client, _device("a").endpoint).status_code == 204
        assert list(_rows()) == ["b"]
        assert _delete(client, _device("a").endpoint).status_code == 404

    def test_다른_사용자의_구독을_지우면_404이고_구독은_남는다(self, users):
        _put(users.as_user("user-a"), _device("a"))

        response = _delete(users.as_user("user-b"), _device("a").endpoint)

        assert response.status_code == 404
        assert _rows()["a"].owner_id == "user-a"


class TestSendTest:
    def test_내_모든_구독으로만_시험_알림을_보낸다(self, users, sender):
        devices = {name: _device(name) for name in ("a", "b", "c")}
        _put(users.as_user("user-a"), devices["a"])
        _put(users.as_user("user-a"), devices["b"])
        _put(users.as_user("user-b"), devices["c"])

        response = users.as_user("user-a").post("/v1/push/test")

        assert response.json() == {"results": [{"outcome": "ok", "status": 201}] * 2}
        assert {info.endpoint: info for info, _ in sender.sent} == {
            devices[name].endpoint: devices[name].subscription for name in ("a", "b")
        }
        assert {message.url for _, message in sender.sent} == {"https://app.example.com"}

    def test_구독이_없으면_보내지_않고_빈_결과다(self, client, sender):
        assert client.post("/v1/push/test").json() == {"results": []}
        assert sender.sent == []

    def test_전송_결과에_따라_구독을_정리하고_결과를_돌려준다(self, client, sender):
        now = utc_now_naive()
        outcomes = {
            "ok": SendResult("ok", 201),
            "gone": SendResult("gone", 410),
            "busy": SendResult("retry", 429, 30),
            "rejected": SendResult("rejected", 403),
            "expired": SendResult("rejected", 403),
        }
        for name, result in outcomes.items():
            _put(client, _device(name))
            sender.results[_device(name).endpoint] = result
        _change("ok", failure_count=2, first_failure_at=now - timedelta(days=3))
        _change("expired", failure_count=2, first_failure_at=now - timedelta(days=1, minutes=1))

        results = client.post("/v1/push/test").json()["results"]

        assert sorted((r["outcome"], r["status"]) for r in results) == [
            ("gone", 410), ("ok", 201), ("rejected", 403), ("rejected", 403), ("retry", 429),
        ]
        rows = _rows()
        assert set(rows) == {"ok", "busy", "rejected"}
        assert (rows["ok"].failure_count, rows["ok"].first_failure_at) == (0, None)
        assert rows["ok"].last_success_at >= now
        assert (rows["busy"].failure_count, rows["busy"].last_success_at) == (0, None)
        assert rows["rejected"].failure_count == 1
        assert rows["rejected"].first_failure_at >= now

    def test_푸시_서버로_보내는_동안_DB_트랜잭션을_열어_두지_않는다(self, client, sender, db_sessions):
        _put(client, _device("a"))
        db_sessions.opened.clear()
        open_transactions = []
        sender.on_send = lambda: open_transactions.extend(s.in_transaction() for s in db_sessions.opened)

        assert client.post("/v1/push/test").status_code == 200

        assert open_transactions == [False]


class TestMemberOnly:
    @pytest.fixture
    def tokens(self, users, monkeypatch) -> Tokens:
        """OIDC 토큰 검증을 켜고, 그 검증을 통과하는 토큰을 만든다"""
        tokens = Tokens()

        async def get_jwks():
            return tokens.jwks

        for obj in _settings_objects():
            monkeypatch.setattr(obj, "OIDC_ENABLED", True)
            monkeypatch.setattr(obj, "OIDC_ISSUER_URL", ISSUER)
            monkeypatch.setattr(obj, "OIDC_AUDIENCE", AUDIENCE)
        monkeypatch.setattr(oidc_client, "get_jwks", get_jwks)
        return tokens

    @pytest.mark.parametrize("method,path,body", [
        ("GET", "/v1/push/config", None),
        ("PUT", SUBSCRIPTIONS, _body(_device("a"))),
        ("DELETE", SUBSCRIPTIONS, {"endpoint": _device("a").endpoint}),
        ("POST", "/v1/push/test", None),
    ])
    def test_회원_토큰만_받고_게스트_토큰은_403이고_토큰이_없으면_401이다(
            self, users, tokens, sender, method, path, body,
    ):
        def call(headers: dict | None = None) -> int:
            return users._client.request(method, path, json=body, headers=headers).status_code

        assert call(tokens.guest("guest-1")) == 403
        assert call() == 401
        assert _rows() == {}
        assert sender.sent == []
        assert call(tokens.member()) == (404 if method == "DELETE" else 204 if method == "PUT" else 200)


class TestAccountPurge:
    def test_계정을_파기하면_그_사용자의_구독만_지운다(self, users):
        _put(users.as_user("user-a"), _device("a"))
        _put(users.as_user("user-a"), _device("b"))
        _put(users.as_user("user-b"), _device("c"))

        with Session(_session_manager.engine) as session:
            delete_user_data(session, "user-a", None)
            session.commit()

        assert list(_rows()) == ["c"]
