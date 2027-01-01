"""알림 발송을 깨우는 Waker (app/wakeup/waker.py)

기다리는 부분(_wait)을 바꿔, 얼마나 자려 했는지 기록하고 테스트가 시간을 흘려보낸다.
"""
import asyncio
import threading
from datetime import datetime, timedelta

import pytest
import pytest_asyncio

from app.domain.notification import resolvers
from app.domain.notification.dispatcher import run_due
from app.domain.notification.resolvers import Send
from app.models.base import utc_now_naive
from app.models.notification import NotificationKind, NotificationStatus
from app.wakeup import waker as waker_module
from app.wakeup.waker import InProcessWaker, create_waker
from tests.domain.notification.conftest import elapsed, ledger  # noqa: F401

pytestmark = pytest.mark.asyncio
TIMEOUT = 5


def _after(seconds: float) -> datetime:
    return utc_now_naive() + timedelta(seconds=seconds)


class FakeTimeWaker(InProcessWaker):
    """자려고 한 시간을 sleeps에 넣고, 당겨지거나 time_passes가 불릴 때까지 기다린다"""

    def __init__(self):
        super().__init__(asyncio.get_running_loop(), self._next)
        self.runs = 0
        self.on_run = lambda: None  # 실행이 하는 일. 다음에 돌 시각을 돌려준다
        self.sleeps: asyncio.Queue[float] = asyncio.Queue()
        self._passed = asyncio.Event()

    def _next(self) -> datetime | None:
        self.runs += 1
        return self.on_run()

    async def _wait(self, seconds: float) -> bool:
        self._passed.clear()
        self.sleeps.put_nowait(seconds)
        waits = [asyncio.ensure_future(e.wait()) for e in (self._moved_up, self._passed)]
        try:
            await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            return self._moved_up.is_set()
        finally:
            for wait in waits:
                wait.cancel()

    def time_passes(self) -> None:
        self._passed.set()

    async def next_sleep(self) -> float:
        return await asyncio.wait_for(self.sleeps.get(), TIMEOUT)


@pytest_asyncio.fixture
async def waker():
    waker = FakeTimeWaker()
    yield waker
    await waker.stop()


async def test_시작하면_바로_한_번_돌고_예약이_없으면_60초를_잔다(waker):
    await waker.start()

    assert await waker.next_sleep() == pytest.approx(60, abs=1)
    assert waker.runs == 1


@pytest.mark.parametrize("due_in,slept", [(10, 10), (59, 59), (61, 60), (24 * 3600, 60)])
async def test_다음_예약_시각까지_자되_60초를_넘기지_않는다(waker, due_in, slept):
    waker.on_run = lambda: _after(due_in)
    await waker.start()

    assert await waker.next_sleep() == pytest.approx(slept, abs=1)


async def test_시간이_지나면_다시_돈다(waker):
    await waker.start()
    for runs in (1, 2, 3):
        await waker.next_sleep()
        assert waker.runs == runs
        waker.time_passes()


async def test_이미_지난_예약이_남아_있으면_자지_않고_이어서_돈다(waker):
    waker.on_run = lambda: _after(-1) if waker.runs < 3 else None
    await waker.start()

    await waker.next_sleep()
    assert waker.runs == 3


@pytest.mark.parametrize("from_thread", [True, False])
async def test_지금_시각의_kick은_자는_루프를_바로_깨운다(waker, from_thread):
    await waker.start()
    await waker.next_sleep()

    if from_thread:
        # 루프가 기다리기 시작한 뒤에 부른다
        threading.Timer(0.05, waker.kick, (_after(0),)).start()
    else:
        waker.kick(_after(0))

    await waker.next_sleep()
    assert waker.runs == 2


async def test_더_이른_kick은_깨어날_시각을_당기고_더_늦은_kick은_미루지_않는다(waker):
    await waker.start()
    await waker.next_sleep()

    waker.kick(_after(20))
    assert await waker.next_sleep() == pytest.approx(20, abs=1)
    waker.kick(_after(40))
    waker.kick(_after(3600))
    waker.kick(_after(10))

    assert await waker.next_sleep() == pytest.approx(10, abs=1)
    assert waker.sleeps.empty()
    assert waker.runs == 1


async def test_도는_동안_온_kick은_끝난_뒤에_다시_돌게_한다(waker):
    def kick_while_running():
        if waker.runs == 1:
            waker.kick(_after(0))
    waker.on_run = kick_while_running
    await waker.start()

    await waker.next_sleep()
    assert waker.runs == 2


async def test_실행이_실패해도_로그를_남기고_60초_뒤에_다시_돈다(waker, monkeypatch):
    logged = []
    monkeypatch.setattr(waker_module.logger, "exception", logged.append)

    def fail_once():
        if waker.runs == 1:
            raise RuntimeError("db")
    waker.on_run = fail_once
    await waker.start()

    assert await waker.next_sleep() == pytest.approx(60, abs=1)
    assert logged == ["notification_run_failed"]
    waker.time_passes()
    await waker.next_sleep()
    assert waker.runs == 2


async def test_실행은_이벤트_루프가_아닌_스레드에서_돈다(waker):
    threads = []
    waker.on_run = lambda: threads.append(threading.current_thread())
    await waker.start()
    await waker.next_sleep()

    assert threads[0] is not threading.current_thread()


async def test_멈추면_태스크가_끝나고_그_뒤의_kick은_돌게_하지_않는다(waker):
    await waker.start()
    await waker.next_sleep()

    await waker.stop()
    waker.kick(_after(0))
    await asyncio.sleep(0)

    assert waker._task.done()
    assert waker.runs == 1


async def test_도는_중에도_실행이_끝나기를_기다리지_않고_멈춘다(waker):
    running, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()

    def block():
        loop.call_soon_threadsafe(running.set)
        release.wait(TIMEOUT)
    waker.on_run = block
    await waker.start()
    await asyncio.wait_for(running.wait(), TIMEOUT)

    try:
        await asyncio.wait_for(waker.stop(), 1)
    finally:
        release.set()

    assert waker._task.done()


async def test_시작하지_않은_waker도_멈출_수_있다(waker):
    await waker.stop()

    assert waker.runs == 0


async def test_루프가_닫힌_뒤의_kick은_예외를_던지지_않는다():
    loop = asyncio.new_event_loop()
    loop.close()

    InProcessWaker(loop, lambda: None).kick(_after(0))


async def test_실제_시계로도_다음_예약_시각에_다시_돈다():
    again = asyncio.Event()
    loop = asyncio.get_running_loop()
    runs = []

    def run():
        runs.append(utc_now_naive())
        if len(runs) == 1:
            return runs[0] + timedelta(seconds=0.05)
        loop.call_soon_threadsafe(again.set)
    waker = InProcessWaker(loop, run)
    await waker.start()
    await asyncio.wait_for(again.wait(), TIMEOUT)
    await waker.stop()

    assert runs[1] - runs[0] >= timedelta(seconds=0.04)


async def test_기동하면_꺼져_있는_동안_밀린_알림을_보내고_유효_시간이_지난_알림은_닫는다(ledger, monkeypatch):  # noqa: F811
    loop, finished = asyncio.get_running_loop(), asyncio.Event()
    monkeypatch.setitem(
        resolvers.RESOLVERS, NotificationKind.FRIEND_REQUEST.value,
        lambda session, notification, now: Send("제목", "본문", "https://app.example.com", ttl=600),
    )
    ledger.subscribe("user-a", "a")
    ledger.schedule("overdue", _after(-600))
    ledger.schedule("expired", _after(-2 * 24 * 3600))

    def run(now):
        result = run_due(now, sender_factory=lambda: ledger.sender)
        loop.call_soon_threadsafe(finished.set)
        return result
    monkeypatch.setattr(waker_module, "run_due", run)

    waker = create_waker(loop)
    await waker.start()
    await asyncio.wait_for(finished.wait(), TIMEOUT)
    await waker.stop()

    assert ledger.row("overdue").status == NotificationStatus.SENT
    assert ledger.row("expired").status == NotificationStatus.SKIPPED
    assert ledger.sent_to() == ["a"]
