"""밖의 예약 서비스를 깨우는 Waker (app/wakeup/waker.py ExternalWaker)

예약 서비스와 발급자는 httpx.MockTransport로 바꾼다. 토큰의 재사용은 tests/realtime/test_worker_client.py가 함께 본다.
"""
import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio

import app.core.config as app_config
from app.realtime import worker_client
from app.realtime.publisher import create_publisher
from app.wakeup import waker as waker_module
from app.wakeup.waker import ExternalWaker, InProcessWaker, create_waker
from tests.core.test_client_credentials import auth_server  # noqa: F401

pytestmark = pytest.mark.asyncio

WAKE_URL = "https://api.example.com/realtime/wake"
PUSH_URL = "https://api.example.com/realtime/push"
DUE_AT = datetime(2027, 1, 1, 12, 0, 0, 123456)


class Scheduler:
    """받은 요청을 기록하고 responses 순서대로 답하는 예약 서비스 (비면 204)"""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.responses: list[int | Exception] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.responses.pop(0) if self.responses else 204
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer, headers={"Location": "https://other.example.com/"} if answer == 307 else {})

    @property
    def authorizations(self) -> list[str]:
        return [request.headers["authorization"] for request in self.requests]


@pytest.fixture
def scheduler(monkeypatch, auth_server):  # noqa: F811
    for name, value in {
        "NOTIFICATION_WAKER": "external",
        "NOTIFICATION_WAKE_URL": WAKE_URL,
        "REALTIME_WORKER_CLIENT_ID": "backend",
        "REALTIME_WORKER_CLIENT_SECRET": "client-secret",
        "REALTIME_WORKER_AUDIENCE": "realtime-worker",
    }.items():
        monkeypatch.setattr(app_config.settings, name, value)
    scheduler = Scheduler()
    monkeypatch.setattr(
        worker_client, "_make_client", lambda: httpx.Client(transport=httpx.MockTransport(scheduler)),
    )
    worker_client._shared_credentials.cache_clear()
    yield scheduler
    worker_client._shared_credentials.cache_clear()


@pytest.fixture
def warnings(monkeypatch) -> list[str]:
    """Waker가 남긴 경고 로그"""
    lines = []
    monkeypatch.setattr(waker_module.logger, "warning", lambda msg, *args: lines.append(msg % args))
    return lines


@pytest_asyncio.fixture
async def waker(scheduler):
    waker = create_waker(asyncio.get_running_loop())
    await waker.start()
    yield waker
    await waker.stop()


async def _kick(waker, due_at: datetime = DUE_AT) -> None:
    """요청을 처리하는 스레드에서처럼 루프 밖에서 부른다"""
    await asyncio.to_thread(waker.kick, due_at)


@pytest.mark.parametrize("due_at,sent", [
    (DUE_AT, "2027-01-01T12:00:00.123456+00:00"),
    (datetime(2027, 1, 1, 12, 0), "2027-01-01T12:00:00+00:00"),
])
async def test_알릴_시각을_UTC로_적어_토큰과_함께_보낸다(waker, scheduler, due_at, sent):
    await _kick(waker, due_at)

    [request] = scheduler.requests
    assert (request.method, str(request.url)) == ("POST", WAKE_URL)
    assert request.headers["authorization"] == "Bearer access-token-1"
    assert json.loads(request.content) == {"due_at": sent}
    assert datetime.fromisoformat(sent) == due_at.replace(tzinfo=UTC)


async def test_publisher와_토큰_하나를_함께_쓰고_한쪽이_401을_받으면_다음_호출이_새로_받는다(
        waker, scheduler, auth_server, monkeypatch,  # noqa: F811
):
    monkeypatch.setattr(app_config.settings, "REALTIME_BACKEND", "cloudflare")
    monkeypatch.setattr(app_config.settings, "REALTIME_PUSH_URL", PUSH_URL)
    publisher = create_publisher(asyncio.get_running_loop())
    scheduler.responses = [202, 401, 202]

    await asyncio.to_thread(publisher.publish, {"user-a"}, {"id": "1"})
    await _kick(waker)
    await asyncio.to_thread(publisher.publish, {"user-a"}, {"id": "2"})
    await _kick(waker)

    assert [str(request.url) for request in scheduler.requests] == [PUSH_URL, WAKE_URL] * 2
    assert scheduler.authorizations == ["Bearer access-token-1"] * 2 + ["Bearer access-token-2"] * 2
    assert len(auth_server.token_requests) == 2


@pytest.mark.parametrize("first", [503, httpx.ReadTimeout("slow"), httpx.ConnectError("down")])
async def test_일시_오류는_한_번_다시_보낸다(waker, scheduler, warnings, first):
    scheduler.responses = [first]

    await _kick(waker)

    assert len(scheduler.requests) == 2
    assert warnings == []


@pytest.mark.parametrize("answers,requests,reason", [
    ([503, 503], 2, "status=503 error=None"),
    ([503, httpx.ReadTimeout("slow")], 2, "status=None error=ReadTimeout"),
    ([400], 1, "status=400 error=None"),
    ([401], 1, "status=401 error=None"),
    ([404], 1, "status=404 error=None"),
    ([307], 1, "status=307 error=None"),
])
async def test_보내지_못하면_예외_없이_로그를_남기고_다음_kick은_다시_보낸다(
        waker, scheduler, warnings, answers, requests, reason,
):
    scheduler.responses = list(answers)

    await _kick(waker)

    assert len(scheduler.requests) == requests
    assert warnings == [f"notification_wake_failed due_at=2027-01-01T12:00:00.123456+00:00 {reason}"]

    await _kick(waker)
    assert len(scheduler.requests) == requests + 1


async def test_기한을_넘기면_다시_보내지_않는다(waker, scheduler, monkeypatch, warnings):
    monkeypatch.setattr(waker_module, "WAKE_DEADLINE_SECONDS", 0)

    await _kick(waker)

    assert scheduler.requests == []
    assert warnings == ["notification_wake_failed due_at=2027-01-01T12:00:00.123456+00:00 status=None error=deadline"]


async def test_토큰을_받지_못하면_예외_없이_로그를_남기고_발급자가_돌아오면_보낸다(
        waker, scheduler, auth_server, warnings,  # noqa: F811
):
    auth_server.token_down = True
    await _kick(waker)
    assert scheduler.requests == []
    assert warnings == ["notification_wake_failed due_at=2027-01-01T12:00:00.123456+00:00 status=None error=token"]

    auth_server.token_down = False
    await _kick(waker)
    assert len(scheduler.requests) == 1


async def test_예상하지_못한_예외도_kick_밖으로_나가지_않는다(waker, scheduler):
    scheduler.responses = [RuntimeError("bug")]

    await _kick(waker)


async def test_wake_주소가_없으면_토큰도_wake도_요청하지_않는다(scheduler, auth_server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(app_config.settings, "NOTIFICATION_WAKE_URL", "")

    await _kick(create_waker(asyncio.get_running_loop()))

    assert scheduler.requests == []
    assert auth_server.token_requests == []


async def test_external은_시작해도_루프에_태스크를_만들지_않는다(scheduler):
    before = asyncio.all_tasks()
    waker = create_waker(asyncio.get_running_loop())

    await waker.start()

    assert isinstance(waker, ExternalWaker)
    assert asyncio.all_tasks() == before
    await waker.stop()


async def test_설정이_기본값이면_InProcessWaker다():
    assert isinstance(create_waker(asyncio.get_running_loop()), InProcessWaker)
