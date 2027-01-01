"""
친구 요청·수락 알림 E2E 테스트

요청이 커밋되면 장부에 행이 생기고 kick이 나간다. 발송은 run_due를 직접 돌리거나 앱의 waker로 확인한다.
"""
import threading
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

import app.core.config as app_config
from app import main
from app.db.session import _session_manager
from app.domain.notification.dispatcher import RunResult, run_due
from app.models.base import utc_now_naive
from app.models.friendship import Friendship
from app.models.notification import Notification, NotificationStatus
from app.shared import uow
from app.wakeup import waker as waker_module
from tests.test_friends_e2e import _friend_code
from tests.webpush.helpers import Device, FakePushSender, turn_push_on

pytestmark = pytest.mark.e2e


@pytest.fixture
def users(multi_user_e2e, monkeypatch):
    turn_push_on(monkeypatch)
    return multi_user_e2e


@pytest.fixture
def sender():
    return FakePushSender()


@pytest.fixture
def a(users):
    return users.as_user("user-a", name="홍길동")


@pytest.fixture
def b(users):
    return users.as_user("user-b", name="김철수")


@asynccontextmanager
async def _no_mcp():
    yield


def _subscribe(client, *names: str) -> None:
    for name in names:
        device = Device(f"https://push.example.com/{name}")
        response = client.put("/v1/push/subscriptions", json={
            "endpoint": device.endpoint, "keys": device.keys, "locale": "ko-KR", "timezone": "Asia/Seoul",
        })
        assert response.status_code == 204, response.text


def _request(sender_client, receiver_client) -> str:
    response = sender_client.post("/v1/friends/requests", json={"friend_code": _friend_code(receiver_client)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _rows() -> list[Notification]:
    with Session(_session_manager.engine, expire_on_commit=False) as session:
        return list(session.exec(select(Notification)).all())


def _run(sender) -> RunResult:
    return run_due(utc_now_naive(), sender_factory=lambda: sender)


def _received(sender) -> set[tuple[str, str]]:
    """(기기 이름, 알림 본문)"""
    return {(info.endpoint.rsplit("/", 1)[1], message.body) for info, message in sender.sent}


def _kicks(items: list[dict]) -> list[dict]:
    return [item for item in items if "kick" in item]


class TestDelivery:
    def test_요청하면_받은_사람의_모든_기기에_수락하면_보낸_사람의_기기에_알림이_간다(self, a, b, sender, after_commit_items):
        _subscribe(a, "a")
        _subscribe(b, "b1", "b2")
        after_commit_items.clear()

        friendship_id = _request(a, b)
        [row] = _rows()
        assert _kicks(after_commit_items) == [{"kick": "notification", "due_at": row.due_at}]
        assert (row.owner_id, str(row.resource_id)) == ("user-b", friendship_id)
        assert _run(sender).sent == 1
        assert _received(sender) == {(name, "홍길동님이 친구 요청을 보냈어요.") for name in ("b1", "b2")}

        sender.sent.clear()
        assert b.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 200
        assert _run(sender).sent == 1
        assert _received(sender) == {("a", "김철수님이 친구 요청을 수락했어요.")}
        assert {n.status for n in _rows()} == {NotificationStatus.SENT}

    def test_이메일로_보낸_요청도_알리고_응답은_대상이_있든_없든_같다(self, a, b, sender):
        _subscribe(b, "b")

        found = a.post("/v1/friends/requests", json={"email": "user-b@example.com"})
        missing = a.post("/v1/friends/requests", json={"email": "nobody@example.com"})

        assert (found.status_code, found.json()) == (missing.status_code, missing.json()) == (202, {"ok": True})
        assert _run(sender).sent == 1
        assert _received(sender) == {("b", "홍길동님이 친구 요청을 보냈어요.")}

    def test_보내기_전에_요청을_취소하면_알림이_가지_않는다(self, a, b, sender):
        _subscribe(b, "b")
        friendship_id = _request(a, b)
        assert a.delete(f"/v1/friends/requests/{friendship_id}").status_code == 200

        assert _run(sender) == RunResult(sent=0, skipped=1, failed=0, next_due_at=None)
        assert sender.sent == []

    def test_취소하고_다시_요청하면_새_요청만_알린다(self, a, b, sender):
        _subscribe(b, "b")
        first = _request(a, b)
        a.delete(f"/v1/friends/requests/{first}")
        _request(a, b)

        result = _run(sender)

        assert (result.sent, result.skipped) == (1, 1)

    def test_앱이_돌고_있으면_요청이_커밋된_뒤_곧바로_기기로_보낸다(self, users, a, b, sender, monkeypatch):
        sent = threading.Event()

        def run(now):
            result = run_due(now, sender_factory=lambda: sender)
            if result.sent:
                sent.set()
            return result
        monkeypatch.setattr(main, "settings", app_config.settings)
        monkeypatch.setattr(main.holiday_task, "run", AsyncMock())
        monkeypatch.setattr(main, "init_db_async", AsyncMock())
        monkeypatch.setattr(main.mcp_server, "run", _no_mcp)
        monkeypatch.setattr(waker_module, "run_due", run)
        previous = uow.set_after_commit_sink(None)
        try:
            with users._client:
                _subscribe(b, "b")
                _request(a, b)
                assert sent.wait(timeout=10)
        finally:
            uow.set_after_commit_sink(previous)

        assert _received(sender) == {("b", "홍길동님이 친구 요청을 보냈어요.")}


class TestCommitBeforeResponse:
    """응답을 보내기 시작할 때 이미 커밋해 kick이 나가 있다 (kick은 장부 행이 커밋된 뒤에만 나간다)"""

    @pytest.fixture
    def at_response(self, users, after_commit_items) -> list[int]:
        """응답마다, 보내기 시작할 때까지 그 요청이 낸 kick의 수"""
        recorded = []

        async def recording(scope, receive, send):
            after_commit_items.clear()

            async def wrapped_send(message):
                if message["type"] == "http.response.start":
                    recorded.append(len(_kicks(after_commit_items)))
                await send(message)

            await main.app(scope, receive, wrapped_send)

        users._client = TestClient(recording)
        return recorded

    def test_친구코드_요청과_수락(self, at_response, a, b):
        _subscribe(a, "a")
        _subscribe(b, "b")

        friendship_id = _request(a, b)
        assert at_response[-1] == 1

        assert b.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 200
        assert at_response[-1] == 1
        assert {row.kind for row in _rows()} == {"friend.request", "friend.accepted"}

    def test_이메일_요청은_받는_사람이_있든_없든_차단했든_같은_응답이다(self, users, at_response, a, b):
        blocking = users.as_user("user-c")
        for client, name in ((b, "b"), (blocking, "c")):
            _subscribe(client, name)
        a.get("/v1/users/me")
        assert blocking.post("/v1/friends/block/user-a").status_code == 200

        responses, recorded = [], []
        for email in ("user-b", "user-b", "user-c", "user-a", "nobody"):
            responses.append(a.post("/v1/friends/requests", json={"email": f"{email}@example.com"}))
            recorded.append(at_response[-1])

        assert {(r.status_code, r.content, tuple(r.headers.items())) for r in responses} == {
            (202, b'{"ok":true}', tuple(responses[0].headers.items())),
        }
        assert recorded == [1, 0, 0, 0, 0]
        assert [row.owner_id for row in _rows()] == ["user-b"]


class TestNoNotification:
    def test_rollback된_요청은_장부에_행도_kick도_남기지_않는다(self, a, b, after_commit_items, monkeypatch):
        _subscribe(b, "b")
        code = _friend_code(b)
        a.get("/v1/users/me")
        after_commit_items.clear()
        written = []

        def fail_to_commit(session):
            uow.flush_and_dispatch_events(session)
            written.extend(session.exec(select(Notification.owner_id)).all())
            raise RuntimeError("commit")
        with monkeypatch.context() as patch:
            patch.setattr(uow, "commit_with_events", fail_to_commit)
            with pytest.raises(RuntimeError, match="commit"):
                a.post("/v1/friends/requests", json={"friend_code": code})

        assert written == ["user-b"]
        assert _rows() == []
        assert _kicks(after_commit_items) == []
        with Session(_session_manager.engine) as session:
            assert session.exec(select(Friendship)).all() == []

    def test_받는_사람에게_구독이_없으면_행도_kick도_없고_요청은_성공한다(self, a, b, after_commit_items):
        _subscribe(a, "a")

        _request(a, b)

        assert _rows() == []
        assert _kicks(after_commit_items) == []

    def test_푸시가_꺼져_있으면_행을_만들지_않고_요청과_수락은_성공한다(self, a, b, monkeypatch):
        _subscribe(a, "a")
        _subscribe(b, "b")
        monkeypatch.setattr(app_config.settings, "VAPID_SUBJECT", "")

        friendship_id = _request(a, b)

        assert b.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 200
        assert _rows() == []

    def test_거절된_요청은_알림을_만들지_않는다(self, a, b):
        _subscribe(b, "b")
        code = _friend_code(b)
        assert a.post("/v1/friends/requests", json={"friend_code": code}).status_code == 201

        assert a.post("/v1/friends/requests", json={"friend_code": code}).status_code == 409
        assert a.post("/v1/friends/requests", json={"email": "user-b@example.com"}).status_code == 202
        assert len(_rows()) == 1

    def test_요청을_받은_사람이_아니면_수락할_수_없고_알림도_생기지_않는다(self, users, a, b):
        _subscribe(a, "a")
        friendship_id = _request(a, b)

        for client in (a, users.as_user("user-c")):
            assert client.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 403

        assert _rows() == []
