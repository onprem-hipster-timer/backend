"""보내기 직전의 확인과 문구 (app/domain/notification/resolvers.py)"""
from datetime import timedelta
from uuid import uuid4

import pytest

import app.core.config as app_config
from app.core.constants import TimerStatus
from app.crud import friendship as friendship_crud
from app.domain.notification.resolvers import Reschedule, Send, Skip, resolve
from app.models.friendship import FriendshipStatus
from app.models.notification import Notification, NotificationKind
from app.models.timer import TimerSession
from app.models.user_profile import UserProfile
from tests.domain.notification.conftest import HOUR, NOW

REQUEST, ACCEPTED, FINISHED = NotificationKind
MINUTE = timedelta(minutes=1)


@pytest.fixture(autouse=True)
def app_url(monkeypatch):
    monkeypatch.setattr(app_config.settings, "APP_BASE_URL", "https://app.example.com")


@pytest.fixture
def friendship(test_session):
    return friendship_crud.create_friendship(test_session, requester_id="requester", addressee_id="addressee")


def _profile(session, sub: str, **values) -> None:
    session.add(UserProfile(sub=sub, friend_code=f"code-{sub}", **values))
    session.flush()


def _resolve(session, kind: str, resource_id):
    notification = Notification(
        owner_id="receiver", kind=kind, dedupe_key="k", resource_id=resource_id, due_at=NOW, expires_at=NOW + HOUR,
    )
    return resolve(session, notification, NOW)


class TestFriendRequest:
    def test_대기_중인_요청이면_보낸_사람의_이름으로_알린다(self, test_session, friendship):
        _profile(test_session, "requester", display_name="홍길동")
        _profile(test_session, "addressee", display_name="김철수")

        assert _resolve(test_session, REQUEST, friendship.id) == Send(
            title="친구 요청을 받았어요", body="홍길동님이 친구 요청을 보냈어요.", url="https://app.example.com",
            ttl=86400, urgency="normal",
        )

    @pytest.mark.parametrize("profile", [None, {"display_name": None}, {"display_name": ""}])
    def test_보낸_사람의_이름을_모르면_이름_없이_알린다(self, test_session, friendship, profile):
        if profile is not None:
            _profile(test_session, "requester", **profile)

        assert _resolve(test_session, REQUEST, friendship.id).body == "누가 보냈는지 확인해 보세요."

    @pytest.mark.parametrize("status", [FriendshipStatus.ACCEPTED, FriendshipStatus.BLOCKED])
    def test_이미_수락했거나_차단했으면_보내지_않는다(self, test_session, friendship, status):
        friendship_crud.update_friendship_status(test_session, friendship, status)

        assert _resolve(test_session, REQUEST, friendship.id) == Skip("request_not_pending")

    def test_취소하거나_거절해_요청이_없으면_보내지_않는다(self, test_session, friendship):
        friendship_id = friendship.id
        friendship_crud.delete_friendship(test_session, friendship)

        assert _resolve(test_session, REQUEST, friendship_id) == Skip("request_not_pending")

    def test_보낸_사람이_휴면_계정이면_보내지_않는다(self, test_session, friendship):
        _profile(test_session, "requester", deletion_requested_at=NOW)

        assert _resolve(test_session, REQUEST, friendship.id) == Skip("requester_dormant")


class TestFriendAccepted:
    @pytest.fixture(autouse=True)
    def accepted(self, test_session, friendship):
        friendship_crud.update_friendship_status(test_session, friendship, FriendshipStatus.ACCEPTED)

    def test_친구가_됐으면_수락한_사람의_이름으로_알린다(self, test_session, friendship):
        _profile(test_session, "requester", display_name="홍길동")
        _profile(test_session, "addressee", display_name="김철수")

        decision = _resolve(test_session, ACCEPTED, friendship.id)

        assert (decision.title, decision.body) == ("새 친구가 생겼어요", "김철수님이 친구 요청을 수락했어요.")

    def test_수락한_사람의_이름을_모르면_이름_없이_알린다(self, test_session, friendship):
        assert _resolve(test_session, ACCEPTED, friendship.id).body == "보낸 친구 요청을 상대가 수락했어요."

    @pytest.mark.parametrize("status", [FriendshipStatus.PENDING, FriendshipStatus.BLOCKED])
    def test_친구_상태가_아니면_보내지_않는다(self, test_session, friendship, status):
        friendship_crud.update_friendship_status(test_session, friendship, status)

        assert _resolve(test_session, ACCEPTED, friendship.id) == Skip("not_friends")

    def test_친구를_삭제했으면_보내지_않는다(self, test_session, friendship):
        friendship_id = friendship.id
        friendship_crud.delete_friendship(test_session, friendship)

        assert _resolve(test_session, ACCEPTED, friendship_id) == Skip("not_friends")

    def test_수락한_사람이_휴면_계정이면_보내지_않는다(self, test_session, friendship):
        _profile(test_session, "addressee", deletion_requested_at=NOW)

        assert _resolve(test_session, ACCEPTED, friendship.id) == Skip("accepter_dormant")


class TestTimerFinished:
    def _add(self, session, *, title: str | None = "알고리즘 공부", **values) -> TimerSession:
        """할당한 25분이 NOW에 끝나는 실행 중 타이머. values로 바꾼다"""
        timer = TimerSession(**{
            "owner_id": "receiver", "title": title, "allocated_duration": 25 * 60, "status": TimerStatus.RUNNING,
            "started_at": NOW - 25 * MINUTE, **values,
        })
        session.add(timer)
        session.flush()
        return timer

    def _decide(self, session, **values):
        return _resolve(session, FINISHED, self._add(session, **values).id)

    def test_종료_기준_시각이_되면_제목과_할당한_시간을_알리고_타이머는_바꾸지_않는다(self, test_session):
        timer = self._add(test_session)
        before = timer.model_dump()

        assert _resolve(test_session, FINISHED, timer.id) == Send(
            title="집중 시간이 끝났어요", body="알고리즘 공부 · 25분", url="https://app.example.com", ttl=600, urgency="high",
        )
        test_session.flush()
        test_session.refresh(timer)
        assert timer.model_dump() == before

    def test_종료_기준_시각까지_조금이라도_남았으면_그_시각과_그로부터_10분으로_미룬다(self, test_session):
        ends_at = NOW + timedelta(microseconds=1)

        decision = self._decide(test_session, started_at=ends_at - 25 * MINUTE)

        assert decision == Reschedule(ends_at, ends_at + 10 * MINUTE)

    def test_재개한_타이머는_남은_시간으로_종료를_판단한다(self, test_session):
        resumed = {"elapsed_time": 20 * 60, "started_at": NOW - 4 * MINUTE}

        assert self._decide(test_session, **resumed) == Reschedule(NOW + MINUTE, NOW + 11 * MINUTE)

    def test_만료로_멈춘_타이머는_보낸다(self, test_session):
        paused = {"status": TimerStatus.PAUSED, "elapsed_time": 25 * 60, "paused_at": NOW}

        assert isinstance(self._decide(test_session, **paused), Send)

    @pytest.mark.parametrize("values", [
        {"status": TimerStatus.PAUSED, "elapsed_time": 25 * 60 - 1, "paused_at": NOW},
        {"status": TimerStatus.COMPLETED, "elapsed_time": 25 * 60, "ended_at": NOW},
        {"status": TimerStatus.CANCELLED, "ended_at": NOW},
    ])
    def test_사용자가_멈췄거나_완료했거나_취소한_타이머는_보내지_않는다(self, test_session, values):
        assert self._decide(test_session, **values) == Skip("timer_stopped")

    def test_삭제한_타이머는_보내지_않는다(self, test_session):
        timer = self._add(test_session)
        timer_id = timer.id
        test_session.delete(timer)
        test_session.flush()

        assert _resolve(test_session, FINISHED, timer_id) == Skip("timer_stopped")

    @pytest.mark.parametrize("title", [None, ""])
    def test_제목이_없으면_할당한_시간만_알린다(self, test_session, title):
        assert self._decide(test_session, title=title).body == "25분 타이머가 끝났어요."

    @pytest.mark.parametrize("seconds,duration", [(45, "45초"), (60, "1분"), (90, "1분 30초"), (5400, "90분")])
    def test_할당한_시간은_분과_초로_적는다(self, test_session, seconds, duration):
        decision = self._decide(test_session, allocated_duration=seconds, started_at=NOW - 2 * HOUR)

        assert decision.body == f"알고리즘 공부 · {duration}"


def test_리졸버가_없는_종류면_보내지_않는다(test_session):
    assert _resolve(test_session, "later.version", uuid4()) == Skip("unknown_kind")


@pytest.mark.parametrize("kind", list(NotificationKind))
def test_모든_종류에_리졸버가_있다(test_session, kind):
    assert _resolve(test_session, kind.value, uuid4()) != Skip("unknown_kind")
