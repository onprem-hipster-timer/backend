"""보내기 직전의 확인과 문구 (app/domain/notification/resolvers.py)"""
from uuid import uuid4

import pytest

import app.core.config as app_config
from app.crud import friendship as friendship_crud
from app.domain.notification.resolvers import Send, Skip, resolve
from app.models.friendship import FriendshipStatus
from app.models.notification import Notification, NotificationKind
from app.models.user_profile import UserProfile
from tests.domain.notification.conftest import HOUR, NOW

REQUEST, ACCEPTED = NotificationKind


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


def test_리졸버가_없는_종류면_보내지_않는다(test_session):
    assert _resolve(test_session, "later.version", uuid4()) == Skip("unknown_kind")


@pytest.mark.parametrize("kind", list(NotificationKind))
def test_모든_종류에_리졸버가_있다(test_session, kind):
    assert _resolve(test_session, kind.value, uuid4()) != Skip("unknown_kind")
