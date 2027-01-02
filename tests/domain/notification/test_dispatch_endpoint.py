"""밖에서 부르는 알림 발송 (POST /internal/notifications/dispatch, app/api/internal.py)

토큰의 모양과 서명 확인은 Kratos 훅과 같은 코드(app/core/auth/service_token.py)를 쓴다.
"""
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import OctKey

from app.api import internal
from app.core.auth import oidc_client
from app.domain.notification import resolvers
from app.domain.notification.dispatcher import run_due
from app.domain.notification.resolvers import Send
from app.main import app
from app.models.base import utc_now_naive
from app.models.notification import NotificationKind
from app.webpush.sender import SendResult
from tests.domain.guest.conftest import AUDIENCE, HOOK_AUDIENCE, HOOK_SUBJECT, ISSUER, Tokens, _settings_objects

DISPATCH = "/internal/notifications/dispatch"
DISPATCH_AUDIENCE = "notification-dispatch"
WORKER_AUDIENCE = "realtime-worker"
SUBJECT = "scheduler"
NOTHING = {"sent": 0, "skipped": 0, "failed": 0, "next_due_at": None}


@pytest.fixture
def configure(monkeypatch):
    def set_all(**values):
        for obj in _settings_objects():
            for name, value in values.items():
                monkeypatch.setattr(obj, name, value)
    return set_all


@pytest.fixture
def tokens():
    return Tokens()


@pytest.fixture
def client(ledger, tokens, configure, monkeypatch):
    configure(
        OIDC_ENABLED=True, OIDC_ISSUER_URL=ISSUER, OIDC_AUDIENCE=AUDIENCE, RATE_LIMIT_ENABLED=False,
        KRATOS_HOOK_JWT_AUDIENCE=HOOK_AUDIENCE, KRATOS_HOOK_JWT_SUBJECTS=HOOK_SUBJECT,
        NOTIFICATION_DISPATCH_JWT_AUDIENCE=DISPATCH_AUDIENCE, NOTIFICATION_DISPATCH_JWT_SUBJECTS=f"other, {SUBJECT}",
    )

    async def get_jwks():
        return tokens.jwks

    monkeypatch.setattr(oidc_client, "get_jwks", get_jwks)
    send = Send(title="제목", body="본문", url="https://app.example.com", ttl=600)
    monkeypatch.setitem(resolvers.RESOLVERS, NotificationKind.FRIEND_REQUEST.value, lambda *_: send)
    monkeypatch.setattr(internal, "run_due", lambda now: run_due(now, sender_factory=lambda: ledger.sender))
    return TestClient(app)


def _bearer(tokens: Tokens, **claims) -> dict[str, str]:
    token = tokens.make(claims.pop("sub", SUBJECT), None, **{"aud": DISPATCH_AUDIENCE, **claims})
    return {"Authorization": f"Bearer {token}"}


def _in(**delta) -> datetime:
    return utc_now_naive() + timedelta(**delta)


# ============ 토큰 ============

def _other_algorithm() -> str:
    """받는 목록에 없는 HS256으로 서명한 토큰"""
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": DISPATCH_AUDIENCE, "sub": SUBJECT, "iat": now - 60, "exp": now + 600}
    return jwt.encode({"alg": "HS256", "kid": "guest-test"}, claims, OctKey.generate_key(256), algorithms=["HS256"])


@pytest.mark.parametrize("headers", [
    lambda tokens: {},
    lambda tokens: {"Authorization": "Bearer"},
    lambda tokens: {"Authorization": "Bearer not-a-jwt"},
    lambda tokens: {"Authorization": "Basic dXNlcjpwYXNz"},
    lambda tokens: {"X-Purge-Token": "value"},
    lambda tokens: _bearer(Tokens()),
    lambda tokens: _bearer(tokens, exp=int(time.time()) - 60),
    lambda tokens: _bearer(tokens, iss="https://other-issuer.example/"),
    lambda tokens: {"Authorization": f"Bearer {_other_algorithm()}"},
], ids=["없음", "값_없음", "JWT_아님", "다른_방식", "다른_헤더", "다른_키", "만료", "다른_발급자", "받지_않는_알고리즘"])
def test_토큰이_없거나_서명_발급자_만료가_맞지_않으면_401이고_보내지_않는다(client, ledger, tokens, headers):
    ledger.subscribe("user-a", "a")
    ledger.schedule("k", _in())

    assert client.post(DISPATCH, headers=headers(tokens)).status_code == 401
    assert ledger.sent_to() == []


@pytest.mark.parametrize("headers", [
    lambda tokens: tokens.member(),
    lambda tokens: tokens.hook(),
    lambda tokens: _bearer(tokens, aud=WORKER_AUDIENCE),
    lambda tokens: _bearer(tokens, aud=AUDIENCE),
    lambda tokens: _bearer(tokens, sub="client"),
    lambda tokens: _bearer(tokens, sub=f"other, {SUBJECT}"),
], ids=["회원_토큰", "훅_토큰", "Worker용_aud", "회원_aud", "허용하지_않은_sub", "설정값_전체인_sub"])
def test_aud나_sub가_맞지_않으면_403이고_보내지_않는다(client, ledger, tokens, headers):
    ledger.subscribe("user-a", "a")
    ledger.schedule("k", _in())

    assert client.post(DISPATCH, headers=headers(tokens)).status_code == 403
    assert ledger.sent_to() == []


def test_dispatch_토큰은_훅과_회원_경로에서_받지_않는다(client, configure, tokens):
    configure(GUEST_ENABLED=True)
    body = {"identity_id": "m", "schema_id": "default"}

    assert client.post("/internal/kratos/hooks/login", json=body, headers=_bearer(tokens)).status_code == 403
    assert client.get("/v1/users/me", headers=_bearer(tokens)).status_code == 401


@pytest.mark.parametrize("empty", [
    {"NOTIFICATION_DISPATCH_JWT_AUDIENCE": ""},
    {"NOTIFICATION_DISPATCH_JWT_SUBJECTS": ""},
    {"NOTIFICATION_DISPATCH_JWT_SUBJECTS": " , "},
])
def test_설정이_하나라도_비어_있으면_토큰과_상관없이_404(client, configure, tokens, empty):
    configure(**empty)

    assert client.post(DISPATCH, headers=_bearer(tokens)).status_code == 404
    assert client.post(DISPATCH).status_code == 404


def test_공개_스키마에_넣지_않는다(client):
    assert DISPATCH not in client.get("/openapi.json").json()["paths"]


# ============ 발송 ============

def test_본문_없이_부르면_보낼_알림을_보내고_수와_다음_시각을_돌려준다(client, ledger, tokens):
    ledger.subscribe("user-a", "a")
    ledger.schedule("due", _in(seconds=-1))
    ledger.schedule("no-device", _in(seconds=-1))
    ledger.change("no-device", owner_id="user-b")
    later = _in(hours=1)
    ledger.schedule("later", later)

    response = client.post(DISPATCH, headers=_bearer(tokens))

    assert response.request.content == b""
    assert response.status_code == 200
    body = response.json()
    assert (body["sent"], body["skipped"], body["failed"]) == (1, 1, 0)
    assert datetime.fromisoformat(body["next_due_at"]) == later.replace(tzinfo=UTC)
    assert ledger.sent_to() == ["a"]


def test_곧바로_다시_부르면_더_보내지_않고_같은_네_키로_답한다(client, ledger, tokens):
    ledger.subscribe("user-a", "a")
    ledger.schedule("k", _in(seconds=-1))

    first, second = (client.post(DISPATCH, headers=_bearer(tokens)).json() for _ in range(2))

    assert (first, second) == ({**NOTHING, "sent": 1}, NOTHING)
    assert ledger.sent_to() == ["a"]


def test_보내는_동안_겹쳐_불러도_한_번만_보낸다(client, ledger, tokens):
    ledger.subscribe("user-a", "a")
    ledger.schedule("k", _in(seconds=-1))
    overlapping = []
    ledger.sender.on_send = lambda: overlapping.append(client.post(DISPATCH, headers=_bearer(tokens)).json())

    assert client.post(DISPATCH, headers=_bearer(tokens)).json()["sent"] == 1

    assert [body["sent"] for body in overlapping] == [0]
    assert ledger.sent_to() == ["a"]


def test_보내지_못한_알림은_다시_보낼_시각을_돌려준다(client, ledger, tokens):
    ledger.subscribe("user-a", "a", "b")
    ledger.schedule("k", _in(seconds=-1))
    for name in ("a", "b"):
        ledger.sender.results[f"https://push.example.com/{name}"] = SendResult("retry", 503)

    body = client.post(DISPATCH, headers=_bearer(tokens)).json()

    assert (body["sent"], body["skipped"], body["failed"]) == (0, 0, 0)
    assert datetime.fromisoformat(body["next_due_at"]) == ledger.row("k").retry_at.replace(tzinfo=UTC)


def test_푸시를_끄면_토큰은_확인하고_장부를_건드리지_않은_채_빈_결과로_답한다(client, ledger, tokens, configure):
    ledger.subscribe("user-a", "a")
    ledger.schedule("k", _in(seconds=-1))
    configure(VAPID_SUBJECT="")

    assert client.post(DISPATCH).status_code == 401
    response = client.post(DISPATCH, headers=_bearer(tokens))

    assert (response.status_code, response.json()) == (200, NOTHING)
    assert ledger.row("k").status == "pending"
