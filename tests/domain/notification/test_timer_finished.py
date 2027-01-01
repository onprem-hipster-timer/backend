"""타이머 명령 → 종료 알림의 예약·변경·취소 → 발송 (app/domain/notification/timer_finished.py)

타이머 명령은 REST로 보내고, 발송은 run_due를 직접 돌린다. 시각은 clock으로 흘려보낸다.
리졸버의 판단은 tests/domain/notification/test_resolvers.py에서 확인한다.
"""
from datetime import timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlmodel import select

import app.core.config as app_config
from app.domain.notification import timer_finished
from app.domain.timer import event_handlers, service
from app.domain.timer.schema import dto
from app.models.notification import Notification, NotificationKind, NotificationStatus
from app.models.timer import TimerSession
from app.shared import uow
from app.webpush.sender import SendResult
from tests.domain.notification.conftest import NOW, Ledger
from tests.webpush.helpers import Device, FakePushSender, turn_push_on

MINUTE = timedelta(minutes=1)
SECOND = timedelta(seconds=1)
PENDING, SENDING, SENT, SKIPPED, FAILED = NotificationStatus
START = NOW + timedelta(microseconds=123456)
END = START + 25 * MINUTE  # 할당한 25분이 끝나는 시각


@pytest.fixture
def clock(monkeypatch):
    """타이머 명령과 알림 예약이 읽는 현재 시각(now). 바꾸기 전에는 START에 멈춰 있다"""
    clock = SimpleNamespace(now=START)
    monkeypatch.setattr(service, "datetime", SimpleNamespace(now=lambda tz=None: clock.now))
    for module in (dto, event_handlers, timer_finished):
        monkeypatch.setattr(module, "utc_now_naive", lambda: clock.now)
    return clock


@pytest.fixture
def ledger(multi_user_e2e, monkeypatch, elapsed):
    turn_push_on(monkeypatch)
    return Ledger(FakePushSender())


class Client:
    """한 사용자의 REST 명령. 성공 상태 코드를 확인한다"""

    def __init__(self, http):
        self._http = http

    def call(self, method: str, path: str, **kwargs):
        response = getattr(self._http, method)(path, **kwargs)
        assert response.is_success, response.text
        return response

    def start(self, **body) -> str:
        body = {"title": "알고리즘 공부", "allocated_duration": 25 * 60, **body}
        return self.call("post", "/v1/timers", json=body).json()["id"]

    def pause(self, timer_id: str) -> None:
        self.call("patch", f"/v1/timers/{timer_id}/pause")

    def resume(self, timer_id: str) -> None:
        self.call("patch", f"/v1/timers/{timer_id}/resume")

    def finish(self, timer_id: str, action: str) -> None:
        self.call("post", f"/v1/timers/{timer_id}/{action}")

    def update(self, timer_id: str, **body) -> None:
        self.call("patch", f"/v1/timers/{timer_id}", json=body)

    def delete(self, timer_id: str) -> None:
        self.call("delete", f"/v1/timers/{timer_id}")

    def add_todo(self) -> str:
        group = self.call("post", "/v1/todos/groups", json={"name": "그룹", "color": "#FF5733"}).json()
        return self.call("post", "/v1/todos", json={"title": "할 일", "todo_group_id": group["id"]}).json()["id"]

    def add_schedule(self) -> str:
        return self.call("post", "/v1/schedules", json={
            "title": "일정", "start_time": "2027-01-01T12:00:00Z", "end_time": "2027-01-01T13:00:00Z",
        }).json()["id"]

    def subscribe(self, device: Device) -> None:
        self.call("put", "/v1/push/subscriptions", json={
            "endpoint": device.endpoint, "keys": device.keys, "locale": "ko-KR", "timezone": "Asia/Seoul",
        })


@pytest.fixture
def me(multi_user_e2e, clock, ledger) -> Client:
    return Client(multi_user_e2e.as_user("user-a"))


@pytest.fixture
def subscribed(ledger):
    ledger.subscribe("user-a", "a")


def _row(ledger, timer_id: str) -> Notification | None:
    return ledger.row(f"timer:{timer_id}:finished")


def _rows(ledger) -> list[Notification]:
    with ledger.session() as session:
        return list(session.exec(select(Notification)).all())


def _stored(ledger, timer_id: str) -> TimerSession:
    with ledger.session() as session:
        return session.get(TimerSession, UUID(timer_id))


def _assert_scheduled(ledger, timer_id: str, due_at) -> None:
    [row] = _rows(ledger)
    assert row == _row(ledger, timer_id)
    assert (row.status, row.due_at, row.expires_at) == (PENDING, due_at, due_at + 10 * MINUTE)


def _kicks(items: list[dict]) -> list:
    return [item["due_at"] for item in items if "kick" in item]


@pytest.mark.usefixtures("subscribed")
class TestTransitions:
    def test_시작하면_끝나는_시각에_소유자에게_보낼_알림을_예약하고_깨운다(self, me, ledger, after_commit_items):
        timer_id = me.start()

        _assert_scheduled(ledger, timer_id, END)
        row = _row(ledger, timer_id)
        assert (row.owner_id, row.kind, row.resource_id) == (
            "user-a", NotificationKind.TIMER_FINISHED, UUID(timer_id),
        )
        assert _kicks(after_commit_items) == [END]

    def test_일시정지하면_알림을_지우고_깨우지_않는다(self, me, ledger, clock, after_commit_items):
        timer_id = me.start()
        after_commit_items.clear()
        clock.now = END - SECOND

        me.pause(timer_id)

        assert _rows(ledger) == []
        assert _kicks(after_commit_items) == []

    def test_이미_끝난_타이머를_일시정지해도_아직_보내지_않은_알림은_그대로_나간다(self, me, ledger, clock):
        timer_id = me.start()
        before = _row(ledger, timer_id)
        clock.now = END + MINUTE

        me.pause(timer_id)
        me.pause(timer_id)

        assert _stored(ledger, timer_id).status == "PAUSED"
        assert _row(ledger, timer_id) == before
        assert ledger.run(clock.now).sent == 1

    def test_재개하면_남은_시간만큼_뒤로_다시_예약한다(self, me, ledger, clock, after_commit_items):
        timer_id = me.start()
        clock.now = START + 10 * MINUTE
        me.pause(timer_id)
        after_commit_items.clear()
        clock.now = START + 60 * MINUTE

        me.resume(timer_id)

        _assert_scheduled(ledger, timer_id, START + 75 * MINUTE)
        assert _kicks(after_commit_items) == [START + 75 * MINUTE]

    @pytest.mark.parametrize("minutes", [35, 20])
    def test_실행_중에_할당_시간을_바꾸면_같은_행의_시각만_바꾼다(self, me, ledger, clock, after_commit_items, minutes):
        timer_id = me.start()
        before = _row(ledger, timer_id)
        after_commit_items.clear()
        clock.now = START + 10 * MINUTE

        me.update(timer_id, allocated_duration=minutes * 60)

        _assert_scheduled(ledger, timer_id, START + minutes * MINUTE)
        assert _row(ledger, timer_id).id == before.id
        assert _kicks(after_commit_items) == [START + minutes * MINUTE]

    def test_제목만_바꾸면_시각은_그대로다(self, me, ledger):
        timer_id = me.start()

        me.update(timer_id, title="새 제목")

        _assert_scheduled(ledger, timer_id, END)

    def test_보낸_뒤에_끝나는_시각이_그대로인_수정과_일시정지는_다시_보내지_않는다(
            self, me, ledger, clock, after_commit_items,
    ):
        timer_id = me.start()
        clock.now = END
        ledger.run(END)
        after_commit_items.clear()

        clock.now = END + MINUTE
        me.update(timer_id, title="새 제목")
        me.pause(timer_id)
        me.update(timer_id, title="또 새 제목")

        assert _row(ledger, timer_id).status == SENT
        assert _kicks(after_commit_items) == []
        assert ledger.run(clock.now).sent == 0
        assert ledger.sent_to() == ["a"]

    def test_끝난_타이머를_보내기_전에_연장하면_멈춘_상태가_되어_알림을_지운다(self, me, ledger, clock):
        timer_id = me.start()
        clock.now = END + MINUTE

        me.update(timer_id, allocated_duration=35 * 60)

        assert _rows(ledger) == []

    def test_보낸_뒤에_연장하고_재개하면_새로_끝나는_시각에_한_번_더_보낸다(self, me, ledger, clock):
        timer_id = me.start()
        ledger.run(END)
        clock.now = END + 5 * MINUTE
        me.update(timer_id, allocated_duration=35 * 60)
        assert _row(ledger, timer_id).status == SENT

        me.resume(timer_id)

        _assert_scheduled(ledger, timer_id, END + 15 * MINUTE)
        assert ledger.run(END + 15 * MINUTE).sent == 1
        assert ledger.sent_to() == ["a", "a"]

    @pytest.mark.parametrize("action", ["stop", "cancel"])
    @pytest.mark.parametrize("state", ["running", "paused", "expired"])
    def test_완료하거나_취소하면_알림을_지운다(self, me, ledger, clock, action, state):
        timer_id = me.start()
        clock.now = END + MINUTE if state == "expired" else START + MINUTE
        if state == "paused":
            me.pause(timer_id)

        me.finish(timer_id, action)

        assert _rows(ledger) == []

    @pytest.mark.parametrize("status", ["DONE", "CANCELLED"])
    def test_연결_Todo를_끝내면_그_Todo의_타이머_알림만_지운다(self, me, ledger, status):
        todo_id = me.add_todo()
        for _ in range(2):
            me.start(todo_id=todo_id)
        other = me.start()

        me.call("patch", f"/v1/todos/{todo_id}", json={"status": status})

        _assert_scheduled(ledger, other, END)

    def test_삭제하면_알림을_지운다(self, me, ledger):
        timer_id = me.start()
        other = me.start()

        me.delete(timer_id)

        _assert_scheduled(ledger, other, END)

    @pytest.mark.parametrize("resource", ["todo", "schedule"])
    def test_연결_리소스와_함께_삭제된_타이머의_알림은_남지만_보내지_않는다(self, me, ledger, resource):
        resource_id = getattr(me, f"add_{resource}")()
        timer_id = me.start(**{f"{resource}_id": resource_id})

        me.call("delete", f"/v1/{resource}s/{resource_id}?linked_timer_policy=delete")

        assert _stored(ledger, timer_id) is None
        _assert_scheduled(ledger, timer_id, END)
        assert ledger.run(END).skipped == 1
        assert (_row(ledger, timer_id).status, _row(ledger, timer_id).last_error) == (SKIPPED, "timer_stopped")
        assert ledger.sent_to() == []

    @pytest.mark.parametrize("resource", ["todo", "schedule"])
    def test_연결_리소스를_지워도_남겨_둔_타이머의_알림은_나간다(self, me, ledger, resource):
        resource_id = getattr(me, f"add_{resource}")()
        me.start(**{f"{resource}_id": resource_id})

        me.call("delete", f"/v1/{resource}s/{resource_id}?linked_timer_policy=unlink")

        assert ledger.run(END).sent == 1

    def test_rollback된_명령은_행도_kick도_남기지_않는다(self, me, ledger, after_commit_items, monkeypatch):
        written = []

        def fail_to_commit(session):
            uow.flush_and_dispatch_events(session)
            written.extend(session.exec(select(Notification.owner_id)).all())
            raise RuntimeError("commit")
        with monkeypatch.context() as patch:
            patch.setattr(uow, "commit_with_events", fail_to_commit)
            with pytest.raises(RuntimeError, match="commit"):
                me.start()

        assert written == ["user-a"]
        assert _rows(ledger) == []
        assert _kicks(after_commit_items) == []

    def test_거절된_명령은_예약을_바꾸지_않는다(self, multi_user_e2e, me, ledger, clock):
        timer_id = me.start()
        clock.now = START + 10 * MINUTE
        mine, other = (multi_user_e2e.as_user(sub) for sub in ("user-a", "user-b"))

        assert mine.patch(f"/v1/timers/{timer_id}", json={"allocated_duration": 60}).status_code == 422
        assert mine.patch(f"/v1/timers/{timer_id}/resume").status_code == 400
        assert other.delete(f"/v1/timers/{timer_id}").status_code == 404

        _assert_scheduled(ledger, timer_id, END)


@pytest.mark.usefixtures("subscribed")
class TestDelivery:
    def test_끝나는_시각에_모든_기기로_보내고_그_전에는_보내지_않는다(self, me, ledger):
        ledger.subscribe("user-a", "a2")
        ledger.subscribe("user-b", "b")
        timer_id = me.start()
        before = _stored(ledger, timer_id)

        assert ledger.run(END - timedelta(microseconds=1)).next_due_at == END
        assert ledger.sent_to() == []
        assert ledger.run(END).sent == 1

        assert sorted(ledger.sent_to()) == ["a", "a2"]
        message = ledger.sender.sent[0][1]
        assert (message.title, message.body) == ("집중 시간이 끝났어요", "알고리즘 공부 · 25분")
        assert (message.url, message.urgency, message.ttl) == ("https://app.example.com", "high", 600)
        assert _stored(ledger, timer_id) == before

    def test_예약한_뒤에_연장하면_새로_끝나는_시각에만_보낸다(self, me, ledger):
        timer_id = me.start()
        me.update(timer_id, allocated_duration=35 * 60)

        assert ledger.run(END).next_due_at == END + 10 * MINUTE
        assert ledger.sent_to() == []
        assert ledger.run(END + 10 * MINUTE).sent == 1
        assert ledger.sender.sent[0][1].body == "알고리즘 공부 · 35분"

    def test_끝나기_전에_일시정지하면_보내지_않는다(self, me, ledger, clock):
        timer_id = me.start()
        clock.now = START + 10 * MINUTE
        me.pause(timer_id)

        assert ledger.run(END).next_due_at is None
        assert ledger.sent_to() == []

    @pytest.mark.parametrize("late,ttl", [(4 * MINUTE, 360), (10 * MINUTE - SECOND, 1)])
    def test_늦어도_10분_안이면_남은_시간만_TTL로_보낸다(self, me, ledger, late, ttl):
        me.start()

        assert ledger.run(END + late).sent == 1
        assert ledger.sender.sent[0][1].ttl == ttl

    def test_끝난_지_10분이_되면_보내지_않는다(self, me, ledger):
        timer_id = me.start()

        assert ledger.run(END + 10 * MINUTE).skipped == 1
        assert (_row(ledger, timer_id).status, _row(ledger, timer_id).last_error) == (SKIPPED, "expired")
        assert ledger.sent_to() == []

    def test_같은_사람의_타이머는_따로_알리고_시간당_상한에_걸리지_않는다(self, me, ledger, clock, monkeypatch):
        monkeypatch.setattr(app_config.settings, "NOTIFICATION_INSTANT_HOURLY_LIMIT", 1)
        me.start(title="첫째")
        paused = me.start(title="멈춤")
        me.start(title="둘째", allocated_duration=30 * 60)
        clock.now = START + MINUTE
        me.pause(paused)

        assert ledger.run(END).next_due_at == END + 5 * MINUTE
        assert ledger.run(END + 5 * MINUTE).sent == 1

        assert [message.body for _, message in ledger.sender.sent] == ["첫째 · 25분", "둘째 · 30분"]

    def test_예약보다_타이머가_늦게_끝나면_보내지_않고_끝나는_시각으로_미룬다(self, me, ledger):
        timer_id = me.start()
        ledger.change(f"timer:{timer_id}:finished", due_at=START, expires_at=START + 10 * MINUTE)

        assert ledger.run(START).next_due_at == END

        _assert_scheduled(ledger, timer_id, END)
        assert ledger.run(END).sent == 1

    def test_보내는_사이에_제목을_바꿔도_한_번만_보낸다(self, me, ledger):
        timer_id = me.start()
        ledger.sender.on_send = lambda: me.update(timer_id, title="새 제목")

        ledger.run(END)
        ledger.run(END + MINUTE)

        assert ledger.sent_to() == ["a"]
        assert _row(ledger, timer_id).status == SENT

    def test_보내는_사이에_연장하면_새로_끝나는_시각에_다시_보낸다(self, me, ledger):
        timer_id = me.start()
        ledger.sender.on_send = lambda: me.update(timer_id, allocated_duration=35 * 60)

        ledger.run(END)

        _assert_scheduled(ledger, timer_id, END + 10 * MINUTE)
        assert ledger.run(END + 10 * MINUTE).sent == 1

    def test_재시도로_보낸_뒤에_제목을_바꿔도_다시_보내지_않는다(self, me, ledger, clock):
        timer_id = me.start()
        ledger.sender.results["https://push.example.com/a"] = SendResult("retry", 503)
        ledger.run(END)
        ledger.sender.results.clear()
        assert ledger.run(END + MINUTE).sent == 1

        clock.now = END + 2 * MINUTE
        me.update(timer_id, title="새 제목")

        assert ledger.run(END + 2 * MINUTE).sent == 0
        assert ledger.sent_to() == ["a", "a"]


class TestSubscription:
    def test_소유자에게_구독이_없으면_예약하지_않는다(self, me, ledger, after_commit_items):
        ledger.subscribe("user-b", "b")

        timer_id = me.start()
        me.update(timer_id, allocated_duration=35 * 60)

        assert _rows(ledger) == []
        assert _kicks(after_commit_items) == []

    def test_타이머가_도는_중에_구독을_만들면_종료_알림을_예약하고_깨운다(self, me, ledger, clock, after_commit_items):
        timer_id = me.start()
        clock.now = END - SECOND

        me.subscribe(Device())

        _assert_scheduled(ledger, timer_id, END)
        assert _kicks(after_commit_items) == [END]
        assert ledger.run(END).sent == 1

    def test_구독을_만들_때_돌고_있는_타이머가_많아도_모두_예약한다(self, me, ledger):
        timer_ids = {me.start() for _ in range(12)}

        me.subscribe(Device())

        assert {str(row.resource_id) for row in _rows(ledger)} == timer_ids

    def test_멈췄거나_끝난_타이머와_다른_사람의_타이머는_예약하지_않는다(self, multi_user_e2e, me, ledger, clock):
        me.start(allocated_duration=10 * 60)  # 끝났지만 아직 확정되지 않은 타이머
        expired, paused, stopped, cancelled = (me.start(allocated_duration=n * 60) for n in (10, 25, 25, 25))
        Client(multi_user_e2e.as_user("user-b")).start()
        clock.now = START + 10 * MINUTE
        me.pause(expired)
        me.pause(paused)
        me.finish(stopped, "stop")
        me.finish(cancelled, "cancel")

        me.subscribe(Device())

        assert _rows(ledger) == []

    def test_다른_사용자가_구독을_넘겨받으면_그_사용자의_타이머를_예약하고_앞_사용자의_알림은_보내지_않는다(
            self, multi_user_e2e, me, ledger, after_commit_items,
    ):
        device = Device("https://push.example.com/shared")
        other = Client(multi_user_e2e.as_user("user-b"))
        me.subscribe(device)
        mine = me.start(title="앞 사용자")
        before = _row(ledger, mine)
        theirs = other.start(title="새 사용자")
        assert _row(ledger, theirs) is None
        after_commit_items.clear()

        other.subscribe(device)

        row = _row(ledger, theirs)
        assert (row.owner_id, row.status, row.due_at, row.expires_at) == ("user-b", PENDING, END, END + 10 * MINUTE)
        assert _kicks(after_commit_items) == [END]
        assert _row(ledger, mine) == before

        result = ledger.run(END)

        assert (result.sent, result.skipped) == (1, 1)
        assert [message.body for _, message in ledger.sender.sent] == ["새 사용자 · 25분"]
        assert (_row(ledger, mine).status, _row(ledger, mine).last_error) == (SKIPPED, "no_subscription")

    def test_이미_있는_내_구독을_다시_등록하면_예약하지_않는다(self, me, ledger):
        device = Device()
        me.subscribe(device)
        timer_id = me.start()
        with ledger.session() as session:
            session.delete(_row(ledger, timer_id))
            session.commit()

        me.subscribe(device)

        assert _rows(ledger) == []

    def test_기기를_하나_더_등록해도_알림은_하나다(self, me, ledger):
        me.subscribe(Device("https://push.example.com/a"))
        timer_id = me.start()

        me.subscribe(Device("https://push.example.com/b"))

        _assert_scheduled(ledger, timer_id, END)
        ledger.run(END)
        assert sorted(ledger.sent_to()) == ["a", "b"]
