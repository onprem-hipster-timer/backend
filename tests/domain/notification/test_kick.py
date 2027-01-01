"""알림 서비스가 커밋 뒤에 내보내는 kick (app/domain/notification/service.py)"""
from datetime import timedelta

import pytest

import app.core.config as app_config
from app.domain.notification.service import cancel, schedule, send_now
from app.models.base import utc_now_naive
from app.models.notification import NotificationKind
from tests.domain.notification.conftest import HOUR, NOW


@pytest.fixture(autouse=True)
def subscribed(ledger):
    ledger.subscribe("user-a", "a")


def _schedule(session, key: str, due_at, owner_id: str = "user-a") -> None:
    schedule(
        session, owner_id=owner_id, kind=NotificationKind.FRIEND_REQUEST, dedupe_key=key, due_at=due_at,
        expires_at=due_at + HOUR,
    )


def _kick(due_at) -> dict:
    return {"kick": "notification", "due_at": due_at}


@pytest.mark.parametrize("hours", [(1, 2, 3), (3, 2, 1), (2, 1, 3)])
def test_한_트랜잭션에서_여러_번_예약하면_순서와_상관없이_가장_이른_시각으로_한_번_나간다(ledger, after_commit_items, hours):
    with ledger.session() as session:
        for hour in hours:
            _schedule(session, f"k{hour}", NOW + hour * HOUR)
        assert after_commit_items == []
        session.commit()

    assert after_commit_items == [_kick(NOW + HOUR)]


def test_send_now는_지금_시각으로_나간다(ledger, after_commit_items):
    before = utc_now_naive()
    with ledger.session() as session:
        _schedule(session, "later", before + HOUR)
        send_now(
            session, owner_id="user-a", kind=NotificationKind.FRIEND_REQUEST, dedupe_key="now",
            expires_at=before + HOUR,
        )
        session.commit()

    [item] = after_commit_items
    assert before <= item["due_at"] <= utc_now_naive()
    assert ledger.row("now").due_at == item["due_at"]


def test_취소만_하면_나가지_않는다(ledger, after_commit_items):
    ledger.schedule("k")
    after_commit_items.clear()

    with ledger.session() as session:
        cancel(session, owner_id="user-a", dedupe_key="k")
        session.commit()

    assert ledger.row("k") is None
    assert after_commit_items == []


def test_예약을_뒤로_미루면_바뀐_시각으로_나간다(ledger, after_commit_items):
    ledger.schedule("k", NOW)
    ledger.schedule("k", NOW + HOUR)

    assert after_commit_items == [_kick(NOW), _kick(NOW + HOUR)]


def test_rollback하면_행도_kick도_남지_않고_앞의_시각이_다음_트랜잭션에_섞이지_않는다(ledger, after_commit_items):
    with ledger.session() as session:
        _schedule(session, "dropped", NOW)
        session.rollback()
        session.commit()
        assert after_commit_items == []

        _schedule(session, "k", NOW + HOUR)
        session.commit()

    assert ledger.row("dropped") is None
    assert after_commit_items == [_kick(NOW + HOUR)]


def test_커밋한_뒤_같은_세션의_다음_트랜잭션은_자기_시각만_내보낸다(ledger, after_commit_items):
    with ledger.session() as session:
        _schedule(session, "first", NOW)
        session.commit()
        _schedule(session, "second", NOW + HOUR)
        session.commit()
        session.commit()

    assert after_commit_items == [_kick(NOW), _kick(NOW + HOUR)]


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_예약_뒤의_SAVEPOINT가_끝나도_가장_이른_시각을_기억한다(ledger, after_commit_items, finish):
    with ledger.session() as session:
        _schedule(session, "early", NOW)
        getattr(session.begin_nested(), finish)()
        _schedule(session, "late", NOW + HOUR)
        session.commit()

    assert after_commit_items == [_kick(NOW)]


def test_행을_만들지_않으면_나가지_않는다(ledger, after_commit_items, monkeypatch):
    ledger.schedule("k", owner_id="no-device")
    ledger.subscribe("user-b", "b")
    monkeypatch.setattr(app_config.settings, "VAPID_SUBJECT", "")
    ledger.schedule("k", owner_id="user-b")

    assert ledger.row("k") is None
    assert after_commit_items == []


def test_이미_보낸_알림을_같은_시각으로_다시_예약하면_나가지_않는다(ledger, after_commit_items):
    ledger.schedule("k", NOW)
    ledger.change("k", status="sent", sent_at=NOW + timedelta(seconds=1))
    after_commit_items.clear()

    ledger.schedule("k", NOW)

    assert after_commit_items == []
