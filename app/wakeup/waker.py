"""
알림 발송(run_due)을 깨우는 Waker

kick(due_at)은 "늦어도 이 시각에는 장부를 보라"는 신호다. 커밋 직후 동기적으로 불리고(스레드풀 워커일 수도 있다)
어떤 경우에도 예외를 던지지 않는다. NOTIFICATION_WAKER로 고른다.

InProcessWaker(inprocess, 기본)는 이 프로세스의 asyncio 태스크다. 시작할 때 한 번 돌고, 그 뒤로는 다음 due_at이나 kick이 알린 시각까지 잔다.
한 번에 MAX_SLEEP_SECONDS를 넘겨 자지 않으므로, 다른 프로세스가 만든 예약도 그 안에 발견한다.

ExternalWaker(external)는 이 프로세스에서 아무것도 돌리지 않고, kick이 받은 시각을 밖의 예약 서비스에 알린다.
시각이 되면 예약 서비스가 POST /internal/notifications/dispatch(app/api/internal.py)를 부른다.

계약과 설정: docs/development/notification.ko.md
테스트: tests/wakeup/test_waker.py, tests/wakeup/test_external_waker.py
"""
import asyncio
import logging
import math
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from typing import Protocol

from starlette.concurrency import run_in_threadpool

import app.core.config as app_config
from app.domain.notification.dispatcher import run_due
from app.models.base import utc_now_naive
from app.realtime.worker_client import WorkerClient, create_worker_client

logger = logging.getLogger(__name__)

MAX_SLEEP_SECONDS = 60.0
# wake 요청에 쓰는 시간 상한 (토큰 요청과 재시도 포함). 커밋 뒤 응답 전에 실행되므로 짧게 둔다
WAKE_DEADLINE_SECONDS = 2.0


class Waker(Protocol):
    def kick(self, due_at: datetime) -> None: ...

    async def start(self) -> None: ...

    async def stop(self) -> None: ...


def _seconds_until(at: datetime) -> float:
    return (at - utc_now_naive()).total_seconds()


class InProcessWaker:
    """loop에서 run을 되풀이한다. run은 스레드풀에서 돌고 다음에 돌 시각을 돌려준다 (없으면 None)"""

    def __init__(self, loop: asyncio.AbstractEventLoop, run: Callable[[], datetime | None]):
        self._loop = loop
        self._run = run
        self._wake_at = math.inf  # 다음에 돌 시각 (loop.time() 기준). 루프 스레드에서만 바꾼다
        self._moved_up = asyncio.Event()  # 자는 동안 _wake_at이 당겨졌다
        self._task: asyncio.Task | None = None

    def kick(self, due_at: datetime) -> None:
        try:
            self._loop.call_soon_threadsafe(self._wake_within, _seconds_until(due_at))
        except RuntimeError:
            # 루프가 닫힌 뒤(종료 중). 행은 장부에 남아 다음 기동 때 나간다
            logger.warning("notification_kick_dropped")

    async def start(self) -> None:
        self._task = self._loop.create_task(self._run_forever())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task

    async def _run_forever(self) -> None:
        while True:
            # 도는 동안 온 kick은 이번 실행이 못 봤을 수 있으므로 끝난 뒤에 다시 돈다
            self._wake_at = math.inf
            next_due_at = None
            try:
                next_due_at = await run_in_threadpool(self._run)
            except Exception:
                logger.exception("notification_run_failed")
            self._wake_within(MAX_SLEEP_SECONDS)
            if next_due_at is not None:
                self._wake_within(_seconds_until(next_due_at))
            await self._sleep()

    def _wake_within(self, seconds: float) -> None:
        """늦어도 seconds 뒤에는 돈다. 이미 더 일찍 돌기로 했으면 그대로 둔다"""
        wake_at = self._loop.time() + seconds
        if wake_at < self._wake_at:
            self._wake_at = wake_at
            self._moved_up.set()

    async def _sleep(self) -> None:
        """_wake_at까지 잔다. 자는 동안 당겨지면 당겨진 시각까지 잔다"""
        while (seconds := self._wake_at - self._loop.time()) > 0:
            self._moved_up.clear()
            if not await self._wait(seconds):
                return

    async def _wait(self, seconds: float) -> bool:
        """seconds가 지나기 전에 _wake_at이 당겨지면 True"""
        try:
            await asyncio.wait_for(self._moved_up.wait(), seconds)
            return True
        except TimeoutError:
            return False


class ExternalWaker:
    """
    url(예약 서비스)에 `{"due_at": "<UTC ISO 8601>"}`를 POST한다. 토큰과 재시도는 app/realtime/worker_client.py

    - url이 비어 있으면 아무것도 하지 않는다. 그때는 예약 서비스의 주기 호출만으로 발송한다
    - 실패는 `notification_wake_failed` 로그만 남긴다. 행은 장부에 남아 다음 dispatch가 보낸다
    """

    def __init__(self, url: str, client: WorkerClient):
        self._url = url
        self._client = client

    def kick(self, due_at: datetime) -> None:
        if not self._url:
            return
        try:
            body = {"due_at": due_at.replace(tzinfo=UTC).isoformat()}
            result = self._client.post(self._url, body, time.monotonic() + WAKE_DEADLINE_SECONDS)
            if not result.ok:
                logger.warning(
                    "notification_wake_failed due_at=%s status=%s error=%s",
                    body["due_at"], result.status, result.error,
                )
        except Exception:
            logger.exception("notification_wake_failed")

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        self._client.close()


def create_waker(loop: asyncio.AbstractEventLoop) -> Waker:
    """NOTIFICATION_WAKER에 맞는 Waker (loop: 앱의 이벤트 루프)"""
    settings = app_config.settings
    if settings.NOTIFICATION_WAKER == "external":
        return ExternalWaker(settings.NOTIFICATION_WAKE_URL, create_worker_client(loop))
    return InProcessWaker(loop, lambda: run_due(utc_now_naive()).next_due_at)
