"""realtime Worker 호출의 토큰 (app/realtime/worker_client.py)

토큰은 앱의 이벤트 루프에서 받는다. 테스트가 도는 루프가 앱의 루프이고, 요청을 처리하는 쪽은 다른 스레드에서 부른다.
재시도와 기한은 tests/realtime/test_publisher.py가 본다.
"""
import asyncio
import time

import httpx
import pytest

import app.core.config as app_config
from app.realtime import publisher as publisher_module
from app.realtime import worker_client
from app.realtime.publisher import CloudflarePublisher, create_publisher
from app.realtime.worker_client import create_worker_client
from tests.core.test_client_credentials import _forms, auth_server  # noqa: F401

pytestmark = pytest.mark.asyncio

URL = "https://api.example.com/realtime/push"
MESSAGE = {"id": "event-1"}


class Worker:
    """받은 Authorization 헤더를 기록하고 status로 답한다"""

    def __init__(self):
        self.authorizations: list[str] = []
        self.status = 202

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.authorizations.append(request.headers["authorization"])
        return httpx.Response(self.status, headers={"Location": "https://other.example.com/"})


@pytest.fixture
def worker(monkeypatch, auth_server):  # noqa: F811
    for name, value in {
        "REALTIME_BACKEND": "cloudflare",
        "REALTIME_PUSH_URL": URL,
        "REALTIME_WORKER_CLIENT_ID": "backend",
        "REALTIME_WORKER_CLIENT_SECRET": "client-secret",
        "REALTIME_WORKER_AUDIENCE": "realtime-worker",
    }.items():
        monkeypatch.setattr(app_config.settings, name, value)
    worker = Worker()
    monkeypatch.setattr(worker_client, "_make_client", lambda: httpx.Client(transport=httpx.MockTransport(worker)))
    worker_client._shared_credentials.cache_clear()
    yield worker
    worker_client._shared_credentials.cache_clear()


def _client() -> worker_client.WorkerClient:
    return create_worker_client(asyncio.get_running_loop())


async def _post(client, seconds: float = 2.0) -> worker_client.WorkerResult:
    return await asyncio.to_thread(client.post, URL, {}, time.monotonic() + seconds)


async def test_클라이언트_설정으로_받은_토큰을_싣고_여러_호출과_인스턴스가_함께_쓴다(worker, auth_server):  # noqa: F811
    first, second = _client(), _client()

    assert [(await _post(client)).ok for client in (first, second, first)] == [True] * 3

    assert worker.authorizations == ["Bearer access-token-1"] * 3
    assert _forms(auth_server) == [("backend", "client-secret", "realtime-worker")]


async def test_만료가_가까운_토큰은_새로_받는다(worker, auth_server):  # noqa: F811
    auth_server.expires_in = 30
    client = _client()

    await _post(client)
    await _post(client)

    assert worker.authorizations == ["Bearer access-token-1", "Bearer access-token-2"]


async def test_401이면_다시_보내지_않고_다음_호출이_토큰을_새로_받는다(worker):
    client = _client()
    worker.status = 401
    assert await _post(client) == (401, None)
    worker.status = 202
    assert (await _post(client)).ok

    assert worker.authorizations == ["Bearer access-token-1", "Bearer access-token-2"]


@pytest.mark.parametrize("status", [302, 307, 403, 404])
async def test_401이_아닌_거절은_토큰을_그대로_두고_리다이렉트도_따라가지_않는다(worker, status):
    client = _client()
    worker.status = status
    assert await _post(client) == (status, None)
    await _post(client)

    assert worker.authorizations == ["Bearer access-token-1"] * 2


async def test_토큰을_받지_못하면_한_번_더_시도하고_Worker는_부르지_않는다(worker, auth_server):  # noqa: F811
    auth_server.token_status = 500
    client = _client()

    assert await _post(client) == (None, "token")
    assert len(auth_server.token_requests) == 2
    assert worker.authorizations == []

    auth_server.token_status = 200
    assert (await _post(client)).ok


async def test_publisher는_발급자가_답하지_않아도_예외_없이_로그만_남긴다(worker, auth_server, monkeypatch):  # noqa: F811
    logged = []
    monkeypatch.setattr(publisher_module.logger, "warning", lambda msg, *args: logged.append(msg % args))
    auth_server.token_down = True
    publisher = create_publisher(asyncio.get_running_loop())
    assert isinstance(publisher, CloudflarePublisher)

    await asyncio.to_thread(publisher.publish, {"user-a"}, MESSAGE)

    assert logged == ["realtime_push_failed id=event-1 users=1 status=None error=token"]


async def test_토큰이_기한_안에_오지_않으면_포기하고_늦게_온_토큰은_다음_호출이_쓴다(worker, monkeypatch):
    client = _client()
    request = client._credentials._request
    answer = asyncio.Event()

    async def slow():
        await answer.wait()
        return await request()

    monkeypatch.setattr(client._credentials, "_request", slow)
    assert await _post(client, seconds=0.05) == (None, "deadline")
    assert worker.authorizations == []

    answer.set()
    while client._credentials.cached() is None:
        await asyncio.sleep(0)
    monkeypatch.setattr(client._credentials, "_request", None)
    assert (await _post(client)).ok


async def test_루프_스레드에서_부르면_토큰을_기다리지_않고_받은_뒤의_호출부터_보낸다(worker):
    client = _client()

    started = time.monotonic()
    assert client.post(URL, {}, started + 2) == (None, "token")
    assert time.monotonic() - started < 1
    while client._credentials.cached() is None:
        await asyncio.sleep(0)

    assert client.post(URL, {}, time.monotonic() + 2).ok
