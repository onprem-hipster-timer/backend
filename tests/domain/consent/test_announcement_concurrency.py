"""PostgreSQL에서 여러 인스턴스가 같은 예고로 함께 기동할 때 (app/domain/consent/service.py record_announcement)

한쪽 트랜잭션을 커밋 전에 멈춰 두고 다른 쪽을 시작한다. 뒤의 기동은 앞 기동의 행을 기다린 뒤 실패 없이 끝나고,
남는 행은 하나이며 처음 기록 시각은 앞 기동의 것이다. SQLite는 행을 잠그지 않으므로 TEST_DATABASE_URL이
PostgreSQL일 때만 돈다.
"""
import asyncio
import os
import threading
from datetime import datetime, timedelta, timezone

import pytest
from sqlmodel import Session, select

import app.core.config as app_config
from app.domain.consent import service
from app.models.consent import ConsentAnnouncement

_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not _DATABASE_URL.startswith("postgresql"), reason="requires PostgreSQL via TEST_DATABASE_URL for row locks"
    ),
]

HOLD_SECONDS = 1
BOUND_SECONDS = 30
STARTED = datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)


@pytest.fixture
def released():
    event = threading.Event()
    yield event
    event.set()


@pytest.fixture(autouse=True)
def announced(monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", "2027-01-01")
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", datetime(2026, 12, 31, 15, tzinfo=timezone.utc))


def _start(engine, recorded=None, released=None) -> datetime:
    """예고를 기록하고 (recorded가 있으면 알린 뒤 released까지 멈췄다가) 커밋한다. 기록한 행의 처음 기록 시각을 돌려준다"""
    with Session(engine) as session:
        row = service.record_announcement(session)
        first_announced_at = row.first_announced_at
        if recorded is not None:
            recorded.set()
            released.wait(BOUND_SECONDS)
        session.commit()
        return first_announced_at


@pytest.mark.asyncio
async def test_같은_예고로_함께_기동하면_한_행만_남고_뒤의_기동도_실패하지_않는다(test_engine, released, monkeypatch):
    clock = {"now": STARTED}
    monkeypatch.setattr(service, "clock", lambda: clock["now"])
    recorded = threading.Event()
    earlier = asyncio.create_task(asyncio.to_thread(_start, test_engine, recorded, released))
    assert await asyncio.to_thread(recorded.wait, BOUND_SECONDS)

    clock["now"] = STARTED + timedelta(seconds=5)
    later = asyncio.create_task(asyncio.to_thread(_start, test_engine))
    done, _ = await asyncio.wait({later}, timeout=HOLD_SECONDS)
    assert not done

    released.set()
    first, second = await asyncio.wait_for(asyncio.gather(earlier, later), BOUND_SECONDS)

    with Session(test_engine) as session:
        [row] = session.exec(select(ConsentAnnouncement)).all()
    assert first == second == row.first_announced_at == datetime(2026, 11, 27, 3, 0)
