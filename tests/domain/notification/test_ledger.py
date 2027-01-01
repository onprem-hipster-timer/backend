"""알림 장부의 저장·취소·잡기·결과 기록 (app/crud/notification.py, app/domain/notification/service.py)"""
from datetime import timedelta
from uuid import uuid4

import pytest

from app.crud import notification as crud
from app.crud.account_deletion import delete_user_data
from app.domain.notification.service import cancel
from app.models.notification import NotificationKind, NotificationStatus
from tests.domain.notification.conftest import HOUR, NOW

MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)
PENDING, SENDING, SENT, SKIPPED, FAILED = NotificationStatus


@pytest.fixture(autouse=True)
def subscribed(ledger):
    ledger.subscribe("user-a", "a")


class TestSchedule:
    def test_처음_예약하면_받은_값으로_pending_행을_만든다(self, ledger):
        resource_id = uuid4()

        ledger.schedule("k", NOW, expires_at=NOW + HOUR, resource_id=resource_id, payload={"n": 1})

        row = ledger.row("k")
        assert (row.owner_id, row.kind, row.resource_id) == ("user-a", NotificationKind.FRIEND_REQUEST, resource_id)
        assert (row.due_at, row.expires_at, row.payload) == (NOW, NOW + HOUR, {"n": 1})
        assert (row.status, row.attempts, row.retry_at, row.claimed_at, row.sent_at) == (PENDING, 0, None, None, None)

    def test_같은_키로_다시_예약하면_행을_늘리지_않고_내용을_바꾼다(self, ledger):
        ledger.schedule("k", NOW, payload={"n": 1})
        before = ledger.row("k")

        ledger.schedule("k", NOW + HOUR, expires_at=NOW + 2 * HOUR)

        after = ledger.row("k")
        assert (after.id, after.created_at) == (before.id, before.created_at)
        assert (after.due_at, after.expires_at, after.payload) == (NOW + HOUR, NOW + 2 * HOUR, None)
        assert after.updated_at > before.updated_at

    def test_같은_키라도_받는_사람이_다르면_따로_저장한다(self, ledger):
        ledger.subscribe("user-b", "b")
        ledger.schedule("k", NOW)
        ledger.schedule("k", NOW + HOUR, owner_id="user-b")

        with ledger.session() as session:
            assert {(n.owner_id, n.due_at) for n in crud.list_due(session, NOW + HOUR, 10)} == {
                ("user-a", NOW), ("user-b", NOW + HOUR),
            }

    @pytest.mark.parametrize("status,sent_at", [(SENDING, None), (SENT, NOW)])
    def test_보냈거나_보내는_중인_알림을_같은_시각으로_다시_예약하면_그대로_둔다(self, ledger, status, sent_at):
        ledger.schedule("k", NOW, payload={"n": 1})
        ledger.change("k", status=status, claimed_at=NOW, sent_at=sent_at, attempts=1)
        before = ledger.row("k")

        ledger.schedule("k", NOW, payload={"n": 2})

        assert ledger.row("k") == before

    @pytest.mark.parametrize("status", [SENT, SENDING, SKIPPED, FAILED])
    def test_끝났거나_보내는_중인_알림을_다른_시각으로_예약하면_처음부터_다시_보낸다(self, ledger, status):
        ledger.schedule("k", NOW)
        ledger.change(
            "k", status=status, attempts=3, retry_at=NOW + 2 * HOUR, claimed_at=NOW, sent_at=NOW, last_error="503",
        )

        ledger.schedule("k", NOW + HOUR)

        row = ledger.row("k")
        assert (row.status, row.due_at, row.attempts) == (PENDING, NOW + HOUR, 0)
        assert (row.retry_at, row.claimed_at, row.last_error) == (None, None, None)
        assert row.sent_at == NOW

    @pytest.mark.parametrize("status", [SKIPPED, FAILED])
    def test_보내지_않고_끝난_알림은_같은_시각으로_예약해도_다시_보낸다(self, ledger, status):
        ledger.schedule("k", NOW)
        ledger.change("k", status=status)

        ledger.schedule("k", NOW)

        assert ledger.row("k").status == PENDING


class TestCancel:
    def _cancel(self, ledger, owner_id: str = "user-a") -> None:
        with ledger.session() as session:
            cancel(session, owner_id=owner_id, dedupe_key="k")
            session.commit()

    @pytest.mark.parametrize("status,remains", [
        (PENDING, False), (SENDING, False), (SENT, True), (SKIPPED, True), (FAILED, True),
    ])
    def test_아직_나가지_않은_행만_지운다(self, ledger, status, remains):
        ledger.schedule("k")
        ledger.schedule("other")
        ledger.change("k", status=status)

        self._cancel(ledger)

        assert (ledger.row("k") is not None) == remains
        assert ledger.row("other") is not None

    def test_없는_키나_다른_사람의_키를_취소해도_아무_일도_없다(self, ledger):
        self._cancel(ledger)
        ledger.schedule("k")

        self._cancel(ledger, "user-b")

        assert ledger.row("k").status == PENDING


class TestClaim:
    def _claim(self, ledger, seen_due_at=NOW, now=NOW) -> bool:
        with ledger.session() as session:
            claimed = crud.claim(session, ledger.row("k").id, seen_due_at, now)
            session.commit()
            return claimed

    def test_잡으면_sending이_되고_같은_행을_다시_잡을_수_없다(self, ledger):
        ledger.schedule("k")

        assert self._claim(ledger, now=NOW + MINUTE) is True
        assert self._claim(ledger, now=NOW + 2 * MINUTE) is False

        row = ledger.row("k")
        assert (row.status, row.claimed_at, row.attempts) == (SENDING, NOW + MINUTE, 1)

    def test_읽은_뒤에_due_at이_바뀌었으면_잡지_못한다(self, ledger):
        ledger.schedule("k", NOW)
        ledger.schedule("k", NOW + HOUR)

        assert self._claim(ledger, seen_due_at=NOW, now=NOW + HOUR) is False
        assert ledger.row("k").status == PENDING

    def test_읽은_뒤에_다른_실행이_재시도로_미뤘으면_그_시각부터_잡는다(self, ledger):
        ledger.schedule("k")
        ledger.change("k", retry_at=NOW + MINUTE)

        assert self._claim(ledger, now=NOW + 59 * SECOND) is False
        assert self._claim(ledger, now=NOW + MINUTE) is True


class TestFinish:
    @pytest.fixture
    def claimed(self, ledger):
        ledger.schedule("k")
        ledger.change("k", status=SENDING, claimed_at=NOW)

    def _finish(self, ledger, claimed_at=NOW) -> bool:
        with ledger.session() as session:
            finished = crud.finish(session, ledger.row("k").id, claimed_at, SENT, sent_at=NOW)
            session.commit()
            return finished

    def test_내가_잡은_행이면_결과를_기록한다(self, ledger, claimed):
        assert self._finish(ledger) is True
        assert (ledger.row("k").status, ledger.row("k").sent_at) == (SENT, NOW)

    def test_보내는_사이에_다시_예약한_행은_덮어쓰지_않는다(self, ledger, claimed):
        ledger.schedule("k", NOW + HOUR)

        assert self._finish(ledger) is False
        assert (ledger.row("k").status, ledger.row("k").due_at) == (PENDING, NOW + HOUR)

    def test_다른_실행이_다시_잡은_행은_덮어쓰지_않는다(self, ledger, claimed):
        ledger.change("k", claimed_at=NOW + 3 * MINUTE)

        assert self._finish(ledger) is False
        assert ledger.row("k").status == SENDING


class TestListDue:
    def test_시각이_된_pending만_이른_순서로_limit개까지_읽는다(self, ledger):
        for minutes in (1, 0, -5, -10):
            ledger.schedule(f"{minutes}", NOW + minutes * MINUTE)
        ledger.schedule("sent", NOW - HOUR)
        ledger.change("sent", status=SENT)

        with ledger.session() as session:
            assert [n.dedupe_key for n in crud.list_due(session, NOW, 10)] == ["-10", "-5", "0"]
            assert [n.dedupe_key for n in crud.list_due(session, NOW, 2)] == ["-10", "-5"]

    def test_재시도를_기다리는_행은_재시도_시각으로_고르고_줄_세운다(self, ledger):
        for key, due_at, retry_at in [
            ("retry", NOW - HOUR, NOW), ("waiting", NOW - 2 * HOUR, NOW + SECOND), ("new", NOW - MINUTE, None),
        ]:
            ledger.schedule(key, due_at)
            ledger.change(key, retry_at=retry_at)

        with ledger.session() as session:
            assert [n.dedupe_key for n in crud.list_due(session, NOW, 10)] == ["new", "retry"]
            assert [n.dedupe_key for n in crud.list_due(session, NOW, 1)] == ["new"]
            assert crud.count_overdue(session, NOW) == 1
        for key in ("retry", "new"):
            ledger.change(key, status=SENT)
        with ledger.session() as session:
            assert crud.next_due_at(session) == NOW + SECOND

    def test_남은_pending의_가장_이른_시각을_돌려주고_없으면_None이다(self, ledger):
        with ledger.session() as session:
            assert crud.next_due_at(session) is None
        ledger.schedule("sent", NOW)
        ledger.change("sent", status=SENT)
        ledger.schedule("late", NOW + 2 * HOUR)
        ledger.schedule("early", NOW + HOUR)

        with ledger.session() as session:
            assert crud.next_due_at(session) == NOW + HOUR


def test_계정을_파기하면_그_사용자가_받을_알림만_지운다(ledger):
    ledger.subscribe("user-b", "b")
    ledger.schedule("mine")
    ledger.schedule("other", owner_id="user-b")

    with ledger.session() as session:
        delete_user_data(session, "user-a", None)
        session.commit()

    assert ledger.row("mine") is None
    assert ledger.row("other") is not None
