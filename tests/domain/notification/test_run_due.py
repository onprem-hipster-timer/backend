"""보낼 시각이 된 알림의 발송 (app/domain/notification/dispatcher.py run_due)

푸시 서버는 FakePushSender, 종류별 결정은 decisions 픽스처로 바꾼다. 리졸버는 tests/domain/notification/test_resolvers.py에서 확인한다.
"""
import threading
from datetime import timedelta

import pytest

import app.core.config as app_config
from app.crud import notification as crud
from app.domain.notification import resolvers
from app.domain.notification.dispatcher import RunResult
from app.domain.notification.resolvers import Reschedule, Send, Skip
from app.models.notification import NotificationKind, NotificationStatus
from app.webpush.sender import SendResult, topic_for
from tests.domain.notification.conftest import HOUR, NOW

MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)
PENDING, SENDING, SENT, SKIPPED, FAILED = NotificationStatus
SEND = Send(title="제목", body="본문", url="https://app.example.com", ttl=600, urgency="high")


@pytest.fixture(autouse=True)
def decisions(monkeypatch) -> dict:
    """dedupe_key마다 리졸버가 돌려줄 결정 (정하지 않으면 SEND). 예외를 넣으면 던진다"""
    answers = {}

    def resolve(session, notification, now):
        answer = answers.get(notification.dedupe_key, SEND)
        if isinstance(answer, Exception):
            raise answer
        return answer

    for kind in NotificationKind:
        monkeypatch.setitem(resolvers.RESOLVERS, kind.value, resolve)
    return answers


@pytest.fixture(autouse=True)
def subscribed(ledger):
    ledger.subscribe("user-a", "a")


def _respond(ledger, **results: SendResult) -> None:
    for name, result in results.items():
        ledger.sender.results[f"https://push.example.com/{name}"] = result


class TestSend:
    def test_시각이_된_알림을_받는_사람의_모든_기기로만_보내고_sent로_기록한다(self, ledger):
        ledger.subscribe("user-a", "a2")
        ledger.subscribe("user-b", "b")
        ledger.schedule("k")
        ledger.schedule("later", NOW + HOUR)

        result = ledger.run()

        assert result == RunResult(sent=1, skipped=0, failed=0, next_due_at=NOW + HOUR)
        assert sorted(ledger.sent_to()) == ["a", "a2"]
        row = ledger.row("k")
        assert (row.status, row.sent_at, row.attempts, row.last_error) == (SENT, NOW, 1, None)
        assert ledger.row("later").status == PENDING

    def test_리졸버의_문구에_키에서_만든_topic과_tag를_붙여_보낸다(self, ledger):
        ledger.schedule("friend:1:request")

        ledger.run()

        [(_, message)] = ledger.sender.sent
        assert (message.title, message.body) == ("제목", "본문")
        assert (message.url, message.urgency) == ("https://app.example.com", "high")
        assert message.topic == message.tag == topic_for("friend:1:request")

    @pytest.mark.parametrize("remaining,ttl", [(HOUR, 600), (600 * SECOND, 600), (90 * SECOND, 90)])
    def test_TTL은_종류의_값과_남은_유효_시간_중_짧은_쪽이다(self, ledger, remaining, ttl):
        ledger.schedule("k", expires_at=NOW + remaining)

        ledger.run()

        assert ledger.sender.sent[0][1].ttl == ttl

    def test_이른_알림부터_limit개까지_보내고_나머지는_다음_실행이_보낸다(self, ledger):
        ledger.subscribe("user-b", "b")
        ledger.schedule("second", NOW - MINUTE, owner_id="user-b")
        ledger.schedule("first", NOW - 2 * MINUTE)

        assert ledger.run(limit=1).next_due_at == NOW - MINUTE
        assert ledger.sent_to() == ["a"]
        assert ledger.run(limit=1).next_due_at is None
        assert ledger.sent_to() == ["a", "b"]

    def test_보낸_알림은_다음_실행에서_다시_보내지_않는다(self, ledger):
        ledger.schedule("k")

        ledger.run()
        assert ledger.run(NOW + MINUTE) == RunResult(sent=0, skipped=0, failed=0, next_due_at=None)

        assert ledger.sent_to() == ["a"]

    def test_보내는_동안_DB_트랜잭션을_열어_두지_않는다(self, ledger, db_sessions):
        ledger.schedule("k")
        open_transactions = []
        ledger.sender.on_send = lambda: open_transactions.extend(s.in_transaction() for s in db_sessions.opened)

        ledger.run()

        assert open_transactions == [False]


class TestSkip:
    def test_유효_시간이_지난_알림은_보내지_않고_닫는다(self, ledger):
        ledger.schedule("expired", NOW - HOUR, expires_at=NOW)
        ledger.schedule("alive", NOW - HOUR, expires_at=NOW + SECOND)

        result = ledger.run()

        assert (result.sent, result.skipped) == (1, 1)
        assert (ledger.row("expired").status, ledger.row("expired").last_error) == (SKIPPED, "expired")
        assert ledger.row("alive").status == SENT

    def test_앞_알림을_보내는_사이에_유효_시간이_지나면_보내지_않는다(self, ledger, elapsed):
        ledger.schedule("first", NOW - MINUTE)
        ledger.schedule("second", NOW, expires_at=NOW + 10 * SECOND)
        ledger.sender.on_send = lambda: elapsed.__setitem__(0, 10.0)

        result = ledger.run()

        assert (result.sent, result.skipped) == (1, 1)
        assert ledger.row("first").sent_at == NOW + 10 * SECOND
        assert (ledger.row("second").status, ledger.row("second").last_error) == (SKIPPED, "expired")

    def test_받는_사람이_휴면_계정이면_보내지_않는다(self, ledger):
        ledger.add_profile("user-a", deletion_requested_at=NOW)
        ledger.schedule("k")

        assert ledger.run().skipped == 1
        assert (ledger.row("k").status, ledger.row("k").last_error) == (SKIPPED, "recipient_dormant")
        assert ledger.sent_to() == []

    def test_예약한_뒤에_구독을_모두_지웠으면_보내지_않는다(self, ledger):
        ledger.schedule("k")
        _respond(ledger, a=SendResult("gone", 410))
        ledger.schedule("first", NOW - MINUTE)

        ledger.run()

        assert (ledger.row("k").status, ledger.row("k").last_error) == (SKIPPED, "no_subscription")
        assert ledger.sent_to() == ["a"]

    def test_리졸버가_건너뛰면_이유를_남긴다(self, ledger, decisions):
        decisions["k"] = Skip("not_pending")
        ledger.schedule("k")

        assert ledger.run() == RunResult(sent=0, skipped=1, failed=0, next_due_at=None)
        assert (ledger.row("k").status, ledger.row("k").last_error) == (SKIPPED, "not_pending")

    def test_리졸버가_없는_종류면_건너뛰고_다른_알림은_보낸다(self, ledger):
        ledger.schedule("unknown", NOW - MINUTE)
        ledger.change("unknown", kind="later.version")
        ledger.schedule("k")

        result = ledger.run()

        assert (result.sent, result.skipped) == (1, 1)
        assert ledger.row("unknown").last_error == "unknown_kind"

    def test_리졸버가_미루면_그_시각에_보내고_미룬_횟수는_시도로_세지_않는다(self, ledger, decisions):
        ledger.schedule("k")
        for minute in range(5):
            decisions["k"] = Reschedule(NOW + (minute + 1) * MINUTE, NOW + HOUR)
            assert ledger.run(NOW + minute * MINUTE).next_due_at == NOW + (minute + 1) * MINUTE
        assert ledger.sent_to() == []
        del decisions["k"]

        assert ledger.run(NOW + 5 * MINUTE).sent == 1
        assert ledger.row("k").attempts == 1

    def test_리졸버가_미루면_유효_시간도_바뀐_값을_따른다(self, ledger, decisions):
        ledger.schedule("k", expires_at=NOW + MINUTE)
        decisions["k"] = Reschedule(NOW + HOUR, NOW + HOUR + 90 * SECOND)
        ledger.run()
        del decisions["k"]

        assert ledger.row("k").expires_at == NOW + HOUR + 90 * SECOND
        assert ledger.run(NOW + HOUR).sent == 1
        assert ledger.sender.sent[0][1].ttl == 90


class TestSendResults:
    def test_기기_하나라도_접수되면_sent이고_결과에_따라_구독을_정리한다(self, ledger):
        ledger.subscribe("user-a", "gone", "busy")
        _respond(ledger, gone=SendResult("gone", 410), busy=SendResult("retry", 503))
        ledger.schedule("k")

        result = ledger.run()

        assert (result.sent, result.next_due_at) == (1, None)
        assert ledger.row("k").status == SENT
        assert ledger.devices() == ["a", "busy"]

    @pytest.mark.parametrize("outcome,status", [("gone", 410), ("rejected", 403)])
    def test_다시_보내도_소용없는_결과뿐이면_failed다(self, ledger, outcome, status):
        _respond(ledger, a=SendResult(outcome, status))
        ledger.schedule("k")

        assert ledger.run() == RunResult(sent=0, skipped=0, failed=1, next_due_at=None)
        assert (ledger.row("k").status, ledger.row("k").last_error) == (FAILED, str(status))

    def test_접수된_기기_없이_일시_오류인_기기가_있으면_다시_시도한다(self, ledger):
        ledger.subscribe("user-a", "gone")
        _respond(ledger, a=SendResult("retry"), gone=SendResult("gone", 404))
        ledger.schedule("k")
        assert ledger.run().next_due_at == NOW + MINUTE

        _respond(ledger, a=SendResult("ok", 201))
        assert ledger.run(NOW + MINUTE).sent == 1


class TestRetry:
    def test_일시_오류면_1분_뒤로_미루고_그_전에는_보내지_않다가_성공하면_끝난다(self, ledger):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")

        assert ledger.run() == RunResult(sent=0, skipped=0, failed=0, next_due_at=NOW + MINUTE)
        ledger.run(NOW + 59 * SECOND)
        assert ledger.sent_to() == ["a"]

        _respond(ledger, a=SendResult("ok", 201))
        assert ledger.run(NOW + MINUTE).sent == 1
        assert (ledger.row("k").attempts, ledger.row("k").last_error) == (2, None)

    def test_재시도로_보낸_알림을_원래_시각으로_다시_예약해도_한_번만_보낸다(self, ledger):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")
        ledger.run()
        assert (ledger.row("k").due_at, ledger.row("k").retry_at) == (NOW, NOW + MINUTE)
        _respond(ledger, a=SendResult("ok", 201))
        ledger.run(NOW + MINUTE)
        ledger.sender.sent.clear()

        ledger.schedule("k")

        assert ledger.run(NOW + 2 * MINUTE) == RunResult(sent=0, skipped=0, failed=0, next_due_at=None)
        assert ledger.row("k").status == SENT
        assert ledger.sent_to() == []

    def test_재시도를_기다리는_알림을_다른_시각으로_예약하면_새_시각에_보낸다(self, ledger):
        _respond(ledger, a=SendResult("retry", 429, 300.0))
        ledger.schedule("k")
        ledger.run()
        _respond(ledger, a=SendResult("ok", 201))

        ledger.schedule("k", NOW + MINUTE)

        assert ledger.run(NOW + MINUTE).sent == 1
        assert ledger.row("k").attempts == 1

    def test_재시도_때_리졸버가_미루면_재시도_시각은_지운다(self, ledger, decisions):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")
        ledger.run()
        decisions["k"] = Reschedule(NOW + HOUR, NOW + 2 * HOUR)

        assert ledger.run(NOW + MINUTE).next_due_at == NOW + HOUR
        assert ledger.row("k").retry_at is None

    def test_3번까지_시도하고_failed로_닫는다(self, ledger):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")

        results = [ledger.run(NOW + n * HOUR) for n in range(5)]

        assert [r.failed for r in results] == [0, 0, 1, 0, 0]
        assert ledger.sent_to() == ["a"] * 3
        assert (ledger.row("k").status, ledger.row("k").attempts) == (FAILED, 3)

    @pytest.mark.parametrize("retry_after,delay", [(None, 60), (0.0, 60), (30.0, 60), (300.0, 300)])
    def test_Retry_After가_1분보다_길면_그만큼_기다린다(self, ledger, retry_after, delay):
        _respond(ledger, a=SendResult("retry", 429, retry_after))
        ledger.schedule("k")

        assert ledger.run().next_due_at == NOW + delay * SECOND

    def test_Retry_After는_응답을_받은_때부터_센다(self, ledger, elapsed):
        _respond(ledger, a=SendResult("retry", 429, 300.0))
        ledger.schedule("k")
        ledger.sender.on_send = lambda: elapsed.__setitem__(0, 7.0)

        assert ledger.run().next_due_at == NOW + 307 * SECOND

    @pytest.mark.parametrize("retry_after,remaining,status", [
        (None, 60 * SECOND, FAILED), (None, 61 * SECOND, PENDING),
        (300.0, 300 * SECOND, FAILED), (1e300, 24 * HOUR, FAILED),
    ])
    def test_다시_보낼_때_유효_시간이_지나_있으면_시도하지_않는다(self, ledger, retry_after, remaining, status):
        _respond(ledger, a=SendResult("retry", 429, retry_after))
        ledger.schedule("k", expires_at=NOW + remaining)

        ledger.run()

        assert ledger.row("k").status == status

    def test_보내는_사이에_다시_예약하면_새_예약이_남는다(self, ledger):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")
        ledger.sender.on_send = lambda: ledger.schedule("k", NOW + HOUR)

        assert ledger.run().next_due_at == NOW + HOUR
        row = ledger.row("k")
        assert (row.status, row.due_at, row.attempts, row.last_error) == (PENDING, NOW + HOUR, 0, None)

    def test_보내는_사이에_같은_시각으로_다시_예약해도_한_번만_보낸다(self, ledger):
        ledger.schedule("k")
        ledger.sender.on_send = lambda: ledger.schedule("k")

        assert ledger.run() == RunResult(sent=1, skipped=0, failed=0, next_due_at=None)
        assert ledger.run(NOW + MINUTE).sent == 0
        assert ledger.sent_to() == ["a"]

    def test_보내는_사이에_취소하면_일시_오류여도_다시_시도하지_않는다(self, ledger):
        _respond(ledger, a=SendResult("retry", 503))
        ledger.schedule("k")

        def cancel():
            with ledger.session() as session:
                crud.delete_by_key(session, "user-a", "k")
                session.commit()
        ledger.sender.on_send = cancel

        assert ledger.run().next_due_at is None
        assert ledger.row("k") is None


class TestRecovery:
    def test_보내던_실행이_끊긴_알림은_2분이_지난_뒤에_다시_보낸다(self, ledger):
        ledger.schedule("k")
        ledger.change("k", status=SENDING, claimed_at=NOW, attempts=1)

        ledger.run(NOW + 2 * MINUTE)
        assert ledger.sent_to() == []
        assert ledger.run(NOW + 2 * MINUTE + SECOND).sent == 1
        assert ledger.row("k").attempts == 2

    def test_3번_모두_끊겼으면_보내지_않고_failed로_닫는다(self, ledger):
        ledger.schedule("k")
        ledger.change("k", status=SENDING, claimed_at=NOW, attempts=3)

        assert ledger.run(NOW + 3 * MINUTE).failed == 1
        assert (ledger.row("k").status, ledger.row("k").last_error) == (FAILED, "interrupted")
        assert ledger.sent_to() == []

    def test_처리하다_예외가_난_알림은_나머지를_막지_않고_2분_뒤에_다시_처리된다(self, ledger, decisions):
        decisions["broken"] = RuntimeError("resolver")
        ledger.schedule("broken", NOW - MINUTE)
        ledger.schedule("k")

        assert ledger.run() == RunResult(sent=1, skipped=0, failed=0, next_due_at=None)
        assert ledger.row("broken").status == SENDING

        del decisions["broken"]
        assert ledger.run(NOW + 3 * MINUTE).sent == 1

    def test_잡는_일이_실패하면_알림을_pending으로_두고_예외를_던진다(self, ledger, monkeypatch):
        ledger.schedule("k")

        def fail(*args):
            raise RuntimeError("db")
        with monkeypatch.context() as patch:
            patch.setattr(crud, "claim", fail)
            with pytest.raises(RuntimeError):
                ledger.run()

        assert ledger.run().sent == 1


class TestOverlap:
    def test_보내는_사이에_다른_실행이_돌아도_한_번만_보낸다(self, ledger):
        ledger.schedule("first", NOW - MINUTE)
        ledger.schedule("second")
        nested = []

        def run_again():
            ledger.sender.on_send = lambda: None
            nested.append(ledger.run())
        ledger.sender.on_send = run_again

        result = ledger.run()

        assert (nested[0].sent, result.sent) == (1, 1)
        assert len(ledger.sent_to()) == 2
        assert {message.tag for _, message in ledger.sender.sent} == {topic_for("first"), topic_for("second")}

    def test_두_실행이_같은_행을_읽은_뒤_차례로_잡으면_한쪽만_보낸다(self, ledger, monkeypatch):
        ledger.schedule("k")
        original, both_read = crud.list_due, threading.Barrier(2, timeout=5)
        # 메모리 SQLite는 연결이 하나라 DB 접근은 한 번에 한 실행만 한다
        database = threading.Lock()
        results = []

        def list_then_wait(session, now, limit):
            due = original(session, now, limit)
            ids = [(row.id, row.due_at) for row in due]
            session.commit()
            database.release()
            both_read.wait()
            database.acquire()
            return [type("Row", (), {"id": i, "due_at": at})() for i, at in ids]

        def run():
            with database:
                results.append(ledger.run())
        monkeypatch.setattr(crud, "list_due", list_then_wait)

        threads = [threading.Thread(target=run) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert sorted(r.sent for r in results) == [0, 1]
        assert ledger.sent_to() == ["a"]


class TestHourlyLimit:
    def test_20번째까지_보내고_21번째는_건너뛴다(self, ledger):
        for n in range(21):
            ledger.schedule(f"{n}", NOW + n * SECOND)

        ledger.run(NOW + 20 * SECOND)

        assert len(ledger.sent_to()) == 20
        assert ledger.row("19").status == SENT
        assert (ledger.row("20").status, ledger.row("20").last_error) == (SKIPPED, "hourly_limit")

    def test_상한은_종류를_합쳐서_받는_사람마다_따로_센다(self, ledger, monkeypatch):
        monkeypatch.setattr(app_config.settings, "NOTIFICATION_INSTANT_HOURLY_LIMIT", 2)
        ledger.subscribe("user-b", "b")
        ledger.schedule("r", NOW)
        ledger.schedule("a", NOW + SECOND, kind=NotificationKind.FRIEND_ACCEPTED)
        ledger.schedule("over", NOW + 2 * SECOND)
        ledger.schedule("other", NOW + 3 * SECOND, owner_id="user-b")

        ledger.run(NOW + 3 * SECOND)

        assert ledger.row("over").status == SKIPPED
        assert ledger.sent_to() == ["a", "a", "b"]

    def test_한_시간이_지난_발송은_세지_않는다(self, ledger, monkeypatch):
        monkeypatch.setattr(app_config.settings, "NOTIFICATION_INSTANT_HOURLY_LIMIT", 1)
        ledger.schedule("first", NOW)
        ledger.run(NOW)
        ledger.schedule("early", NOW + HOUR - SECOND)
        ledger.run(NOW + HOUR - SECOND)
        ledger.schedule("after", NOW + HOUR)
        ledger.run(NOW + HOUR)

        assert [ledger.row(key).status for key in ("first", "early", "after")] == [SENT, SKIPPED, SENT]

    def test_보내지_않은_알림은_세지_않는다(self, ledger, decisions, monkeypatch):
        monkeypatch.setattr(app_config.settings, "NOTIFICATION_INSTANT_HOURLY_LIMIT", 1)
        decisions["skipped"] = Skip("not_pending")
        _respond(ledger, a=SendResult("rejected", 403))
        ledger.schedule("skipped", NOW)
        ledger.schedule("failed", NOW)
        ledger.run()
        _respond(ledger, a=SendResult("ok", 201))

        ledger.schedule("k", NOW + SECOND)

        assert ledger.run(NOW + SECOND).sent == 1


class TestLog:
    @pytest.fixture
    def logged(self, monkeypatch) -> list[str]:
        from app.domain.notification import dispatcher, service

        lines = []
        for module in (dispatcher, service):
            for level in ("info", "warning"):
                monkeypatch.setattr(module.logger, level, lambda msg, *args: lines.append(msg % args))
        return lines

    def test_알림_하나의_예약부터_전송까지를_id로_따라갈_수_있다(self, ledger, logged):
        ledger.subscribe("user-a", "gone")
        _respond(ledger, gone=SendResult("gone", 410))
        ledger.schedule("k", NOW)
        ledger.schedule("k", NOW + MINUTE)
        notification_id = ledger.row("k").id
        ledger.run(NOW + MINUTE)

        mine = [line for line in logged if f"id={notification_id}" in line]
        assert [line.split()[0] for line in mine] == [
            "notification_scheduled", "notification_changed", "notification_claimed", "notification_sent",
        ]
        assert set(mine[-1].split("statuses=")[1].split(",")) == {"201", "410"}

    def test_due_at이_5분_넘게_지난_pending_행의_수를_실행마다_남긴다(self, ledger, logged):
        ledger.schedule("old", NOW - 5 * MINUTE - SECOND)
        ledger.schedule("recent", NOW - 5 * MINUTE)

        ledger.run()
        ledger.run()

        assert [line.split()[1] for line in logged if line.startswith("notification_run")] == ["overdue=1", "overdue=0"]
