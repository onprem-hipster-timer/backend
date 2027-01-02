"""
realtime Worker 호출

backend가 Worker를 부르는 모든 요청(소켓 push, 알림 wake)이 같은 클라이언트(REALTIME_WORKER_*)로 받은 토큰 하나를
함께 쓴다. 토큰은 app/core/auth/client_credentials.py로 받고, Worker가 401로 답하면 버려 다음 호출이 새로 받는다.

계약과 설정: docs/development/realtime-adapter.ko.md
테스트: tests/realtime/test_worker_client.py, tests/wakeup/test_external_waker.py
"""
import asyncio
import threading
import time
from functools import lru_cache
from typing import NamedTuple

import httpx

from app.core import config as app_config
from app.core.auth.client_credentials import ClientCredentials


class WorkerResult(NamedTuple):
    """마지막 시도의 응답 상태 코드나, 응답을 받지 못한 이유"""

    status: int | None
    error: str | None

    @property
    def ok(self) -> bool:
        return self.status is not None and httpx.codes.is_success(self.status)


class _TokenUnavailable(Exception):
    pass


def _make_client() -> httpx.Client:
    return httpx.Client()


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


class WorkerClient:
    """
    커밋 직후 동기적으로 불린다(대개 스레드풀 워커). loop는 앱의 이벤트 루프이고 토큰 요청은 거기서 돈다

    - 토큰을 받지 못함·연결 오류·5xx는 한 번 재시도하고, 그 밖의 응답은 재시도하지 않는다. 리다이렉트는 따라가지 않는다
    - deadline(time.monotonic)까지만 시도한다 (각 시도의 timeout = 남은 시간)
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, credentials: ClientCredentials):
        self._loop = loop
        self._credentials = credentials
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()

    def post(self, url: str, body: dict, deadline: float) -> WorkerResult:
        result = WorkerResult(None, None)
        for _ in range(2):
            try:
                token = self._token(_remaining(deadline))
                response = self._http().post(
                    url, json=body, headers={"Authorization": f"Bearer {token}"}, timeout=_remaining(deadline),
                )
            except TimeoutError:
                return WorkerResult(result.status, "deadline")
            except _TokenUnavailable:
                result = WorkerResult(None, "token")
                continue
            except httpx.TransportError as exc:
                result = WorkerResult(None, type(exc).__name__)
                continue
            result = WorkerResult(response.status_code, None)
            if response.status_code == 401:
                self._credentials.discard()
            if response.status_code < 500:
                break
        return result

    def _token(self, timeout: float) -> str:
        """가진 토큰이나, 루프에서 새로 받은 토큰. 기한을 넘긴 토큰 요청은 계속 돌아 다음 호출이 그 토큰을 쓴다"""
        token = self._credentials.cached()
        if token is None:
            request = asyncio.run_coroutine_threadsafe(self._credentials.token(), self._loop)
            # 루프 스레드에서 기다리면 그 요청이 돌지 못하므로, 맡겨만 두고 이번에는 받지 못한 것으로 본다
            token = None if self._on_loop() else request.result(timeout)
        if token is None:
            raise _TokenUnavailable
        return token

    def _on_loop(self) -> bool:
        try:
            return asyncio.get_running_loop() is self._loop
        except RuntimeError:
            return False

    def _http(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                self._client = _make_client()
            return self._client

    def close(self) -> None:
        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None


@lru_cache
def _shared_credentials(client_id: str, client_secret: str, audience: str) -> ClientCredentials:
    """클라이언트 설정마다 하나. publisher와 waker가 같은 토큰을 쓴다"""
    return ClientCredentials(client_id, client_secret, audience)


def create_worker_client(loop: asyncio.AbstractEventLoop) -> WorkerClient:
    settings = app_config.settings
    return WorkerClient(loop, _shared_credentials(
        settings.REALTIME_WORKER_CLIENT_ID, settings.REALTIME_WORKER_CLIENT_SECRET, settings.REALTIME_WORKER_AUDIENCE,
    ))
