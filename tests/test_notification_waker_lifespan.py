"""앱이 알림 waker를 시작하고 커밋 후 큐와 잇는 부분 (app/main.py)"""
from contextlib import asynccontextmanager
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from sqlmodel import Session

import app.core.config as app_config
from app import main
from app.main import app, lifespan, route_after_commit
from app.shared.uow import enqueue_after_commit, set_after_commit_sink
from tests.webpush.helpers import turn_push_on

DUE_AT = datetime(2027, 1, 1, 12, 0)
KICK = {"kick": "notification", "due_at": DUE_AT}


class FakeWaker:
    def __init__(self):
        self.calls = []

    def kick(self, due_at: datetime) -> None:
        self.calls.append(due_at)

    async def start(self) -> None:
        self.calls.append("start")

    async def stop(self) -> None:
        self.calls.append("stop")


class FakePublisher:
    def __init__(self):
        self.published = []

    def publish(self, users: set[str], message: dict) -> None:
        self.published.append((users, message))

    def close(self) -> None:
        pass


@pytest.fixture
def waker():
    return FakeWaker()


@pytest.fixture
def publisher():
    return FakePublisher()


def test_kick_항목은_waker로_실시간_항목은_publisher로_간다(test_engine, waker, publisher):
    previous = set_after_commit_sink(route_after_commit(publisher, waker))
    try:
        with Session(test_engine) as session:
            enqueue_after_commit(session, {"users": {"user-a"}, "message": {"id": "1"}})
            enqueue_after_commit(session, KICK, key="notification.kick")
            enqueue_after_commit(session, {"users": {"user-b"}, "message": {"id": "2"}})
            session.commit()
    finally:
        set_after_commit_sink(previous)

    assert waker.calls == [DUE_AT]
    assert publisher.published == [({"user-a"}, {"id": "1"}), ({"user-b"}, {"id": "2"})]


@pytest.fixture
def app_start(monkeypatch, waker, publisher):
    """외부 서버와 DB를 쓰는 시작 작업을 빼고 lifespan을 돌린다"""
    @asynccontextmanager
    async def no_mcp():
        yield

    monkeypatch.setattr(main, "create_waker", lambda loop: waker)
    monkeypatch.setattr(main, "create_publisher", lambda loop: publisher)
    monkeypatch.setattr(main.holiday_task, "run", AsyncMock())
    for name in ("init_db_sync", "record_consent_announcement"):
        monkeypatch.setattr(main, name, lambda: None)
    monkeypatch.setattr(main, "init_db_async", AsyncMock())
    monkeypatch.setattr(main.mcp_server, "run", no_mcp)


@pytest.mark.asyncio
async def test_푸시를_켜면_앱과_함께_waker를_시작하고_멈춘다(app_start, waker, monkeypatch):
    turn_push_on(monkeypatch)
    monkeypatch.setattr(main, "settings", app_config.settings)

    async with lifespan(app):
        assert waker.calls == ["start"]

    assert waker.calls == ["start", "stop"]


@pytest.mark.asyncio
async def test_푸시가_꺼져_있으면_waker를_시작하지_않는다(app_start, waker, monkeypatch):
    monkeypatch.setattr(main.settings, "VAPID_SUBJECT", "")

    async with lifespan(app):
        assert "start" not in waker.calls
