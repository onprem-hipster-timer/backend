"""external 모드의 앱: 타이머 명령 → 예약 서비스에 시각을 알림 → 그 시각의 dispatch가 발송

앱은 lifespan까지 돌리고, 예약 서비스와 발급자는 httpx.MockTransport로, 푸시 서버는 FakePushSender로 바꾼다.
"""
import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import httpx
import pytest

import app.core.config as app_config
from app import main
from app.api import internal
from app.core.auth import oidc_client
from app.domain.notification import dispatcher
from app.realtime import worker_client
from app.shared import uow
from app.wakeup import waker as waker_module
from tests.core.test_client_credentials import auth_server  # noqa: F401
from tests.core.test_kratos_admin import ISSUER
from tests.domain.guest.conftest import Tokens, _settings_objects
from tests.webpush.helpers import Device, FakePushSender, turn_push_on

pytestmark = pytest.mark.e2e

WAKE_URL = "https://api.example.com/realtime/wake"


@pytest.fixture
def wakes(multi_user_e2e, auth_server, monkeypatch) -> list[datetime]:  # noqa: F811
    """external 모드로 도는 앱이 예약 서비스에 알린 시각"""
    turn_push_on(monkeypatch)
    for obj in _settings_objects():
        for name, value in {
            "OIDC_ISSUER_URL": ISSUER,
            "NOTIFICATION_WAKER": "external",
            "NOTIFICATION_WAKE_URL": WAKE_URL,
            "REALTIME_WORKER_CLIENT_ID": "backend",
            "REALTIME_WORKER_CLIENT_SECRET": "client-secret",
            "REALTIME_WORKER_AUDIENCE": "realtime-worker",
            "NOTIFICATION_DISPATCH_JWT_AUDIENCE": "notification-dispatch",
            "NOTIFICATION_DISPATCH_JWT_SUBJECTS": "scheduler",
        }.items():
            monkeypatch.setattr(obj, name, value)
    received = []

    def scheduler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == WAKE_URL
        received.append(datetime.fromisoformat(json.loads(request.content)["due_at"]))
        return httpx.Response(204)

    @asynccontextmanager
    async def no_mcp():
        yield

    monkeypatch.setattr(worker_client, "_make_client", lambda: httpx.Client(transport=httpx.MockTransport(scheduler)))
    monkeypatch.setattr(main, "settings", app_config.settings)
    monkeypatch.setattr(main.holiday_task, "run", AsyncMock())
    monkeypatch.setattr(main, "init_db_async", AsyncMock())
    monkeypatch.setattr(main.mcp_server, "run", no_mcp)
    monkeypatch.setattr(waker_module, "InProcessWaker", None)  # 앱 안에서 도는 루프를 만들면 기동이 실패한다
    worker_client._shared_credentials.cache_clear()
    previous = uow.set_after_commit_sink(None)
    with multi_user_e2e._client:
        yield received
    uow.set_after_commit_sink(previous)
    worker_client._shared_credentials.cache_clear()


def test_타이머를_시작하면_종료_시각을_알리고_그_시각의_dispatch가_한_번_보낸다(
        multi_user_e2e, wakes, auth_server, monkeypatch,  # noqa: F811
):
    sender, tokens, device = FakePushSender(), Tokens(), Device("https://push.example.com/a")
    monkeypatch.setattr(oidc_client, "get_jwks", AsyncMock(return_value=tokens.jwks))
    monkeypatch.setattr(
        internal, "run_due", lambda now: dispatcher.run_due(now, sender_factory=lambda: sender),
    )
    user = multi_user_e2e.as_user("user-a")
    assert user.put("/v1/push/subscriptions", json={
        "endpoint": device.endpoint, "keys": device.keys, "locale": "ko-KR", "timezone": "Asia/Seoul",
    }).status_code == 204

    def dispatch(at: datetime) -> dict:
        monkeypatch.setattr(internal, "utc_now_naive", lambda: at.replace(tzinfo=None))
        token = tokens.make("scheduler", None, aud="notification-dispatch", iss=ISSUER)
        response = user.post("/internal/notifications/dispatch", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 200, response.text
        return response.json()

    timer = user.post("/v1/timers", json={"title": "공부", "allocated_duration": 1500})
    assert timer.status_code == 201
    [end] = wakes
    timer_id = timer.json()["id"]

    # 일찍 부르면 보내지 않고 남은 알림의 시각을 답한다
    early = dispatch(end - timedelta(minutes=1))
    assert (early["sent"], datetime.fromisoformat(early["next_due_at"])) == (0, end)

    # 연장하면 바뀐 시각을 알리고, 예전 시각의 dispatch는 그 시각을 답한다
    assert user.patch(f"/v1/timers/{timer_id}", json={"allocated_duration": 2100}).status_code == 200
    assert wakes == [end, end + timedelta(minutes=10)]
    stale = dispatch(end)
    assert (stale["sent"], datetime.fromisoformat(stale["next_due_at"])) == (0, wakes[1])

    nothing_left = {"skipped": 0, "failed": 0, "next_due_at": None}
    assert dispatch(wakes[1]) == {"sent": 1, **nothing_left}
    assert dispatch(wakes[1]) == {"sent": 0, **nothing_left}
    assert [info.endpoint for info, _ in sender.sent] == [device.endpoint]
    assert len(auth_server.token_requests) == 1
