"""PostgreSQL에서 같은 친구 관계를 쓰는 요청이 겹칠 때 (/v1/friends의 수락·거절·취소·삭제·차단·차단 해제)

친구 관계를 바꾸거나 지우는 요청은 그 행을 FOR UPDATE로 잠그고 다시 읽는다. 겹친 요청은 앞 요청이 남긴 상태로 판단한다.

- 수락이 진행 중이면 보낸 쪽의 취소는 기다렸다가 400 FriendRequestNotPendingError이고 친구 관계가 남는다
- 취소가 진행 중이면 수락은 기다렸다가 404 FriendshipNotFoundError다
- 두 사람이 함께 친구를 끊으면 나중 것은 기다렸다가 404 FriendshipNotFoundError다
- 친구 끊기가 진행 중이면 상대의 차단은 기다렸다가 새 차단 관계를 만든다
- 같은 차단을 두 번 풀면 나중 것은 기다렸다가 404 FriendshipNotFoundError다
- 관계가 없는 두 사람이 서로를 함께 차단하거나 한쪽의 친구 요청과 다른 쪽의 차단이 겹치면, 나중 차단은 앞 요청이 만든
  행을 다시 읽어 차례로 했을 때처럼 차단한 사람을 자기로 바꾸고 200이다

도구는 tests/concurrency.py
"""
import pytest

from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _friend_code(client) -> str:
    return client.get("/v1/users/me").json()["friend_code"]


def _request(sender, receiver) -> str:
    response = sender.post("/v1/friends/requests", json={"friend_code": _friend_code(receiver)})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _befriend(sender, receiver) -> str:
    friendship_id = _request(sender, receiver)
    assert receiver.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 200
    return friendship_id


def _users(multi_user_e2e):
    return multi_user_e2e.as_user("user-a"), multi_user_e2e.as_user("user-b")


def test_cancel_waiting_behind_accept_is_rejected(multi_user_e2e):
    a, b = _users(multi_user_e2e)
    friendship_id = _request(a, b)

    first, second = run_behind(
        lambda: b.post(f"/v1/friends/requests/{friendship_id}/accept"),
        lambda: a.delete(f"/v1/friends/requests/{friendship_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 400, second.text
    assert second.json()["error_type"] == "FriendRequestNotPendingError"
    assert a.get("/v1/friends/check/user-b").json() is True


def test_accept_waiting_behind_cancel_is_not_found(multi_user_e2e):
    a, b = _users(multi_user_e2e)
    friendship_id = _request(a, b)

    first, second = run_behind(
        lambda: a.delete(f"/v1/friends/requests/{friendship_id}"),
        lambda: b.post(f"/v1/friends/requests/{friendship_id}/accept"),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "FriendshipNotFoundError"


def test_second_removal_waits_and_is_not_found(multi_user_e2e):
    a, b = _users(multi_user_e2e)
    friendship_id = _befriend(a, b)

    first, second = run_behind(
        lambda: a.delete(f"/v1/friends/{friendship_id}"),
        lambda: b.delete(f"/v1/friends/{friendship_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "FriendshipNotFoundError"


def test_block_waiting_behind_removal_blocks(multi_user_e2e):
    a, b = _users(multi_user_e2e)
    friendship_id = _befriend(a, b)

    first, second = run_behind(
        lambda: a.delete(f"/v1/friends/{friendship_id}"),
        lambda: b.post("/v1/friends/block/user-a"),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "blocked"
    assert second.json()["id"] != friendship_id


def test_second_unblock_waits_and_is_not_found(multi_user_e2e):
    a, _ = _users(multi_user_e2e)
    assert a.post("/v1/friends/block/user-b").status_code == 200

    first, second = run_behind(
        lambda: a.delete("/v1/friends/block/user-b"),
        lambda: a.delete("/v1/friends/block/user-b"),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "FriendshipNotFoundError"


@pytest.mark.parametrize("first_request", [
    pytest.param(lambda a, code: a.post("/v1/friends/block/user-b"), id="block"),
    pytest.param(lambda a, code: a.post("/v1/friends/requests", json={"friend_code": code}), id="request"),
])
def test_block_waiting_behind_new_relation_blocks_it(multi_user_e2e, first_request):
    a, b = _users(multi_user_e2e)
    code = _friend_code(b)

    first, second = run_behind(
        lambda: first_request(a, code),
        lambda: b.post("/v1/friends/block/user-a"),
    )

    assert first.status_code in (200, 201), first.text
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert (second.json()["status"], second.json()["blocked_by"]) == ("blocked", "user-b")
