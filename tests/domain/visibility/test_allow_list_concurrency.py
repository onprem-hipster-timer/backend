"""PostgreSQL에서 선택한 친구 목록을 바꾸는 요청과 친구 끊기가 겹칠 때
(PUT /v1/visibility/{resource_type}/{resource_id}, DELETE /v1/friends/{friendship_id})

친구를 끊으면 양쪽의 허용 목록에서 상대를 지운다. 허용 목록은 한 DELETE 문으로 지워 이미 지워진 항목은 건너뛴다.

- 공개 범위 변경과 친구 끊기는 어느 쪽이 먼저든 둘 다 200이다

도구는 tests/concurrency.py
"""
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _friends(multi_user_e2e):
    """친구인 user-a, user-b와 친구 관계 id"""
    a, b = multi_user_e2e.as_user("user-a"), multi_user_e2e.as_user("user-b")
    code = b.get("/v1/users/me").json()["friend_code"]
    friendship_id = a.post("/v1/friends/requests", json={"friend_code": code}).json()["id"]
    assert b.post(f"/v1/friends/requests/{friendship_id}/accept").status_code == 200
    return a, b, friendship_id


def _schedule_visibility(client) -> str:
    response = client.post(
        "/v1/schedules",
        json={"title": "공유", "start_time": "2030-01-01T10:00:00Z", "end_time": "2030-01-01T11:00:00Z"},
    )
    assert response.status_code == 201, response.text
    return f"/v1/visibility/schedule/{response.json()['id']}"


def test_friend_removal_waiting_behind_visibility_change_succeeds(multi_user_e2e):
    a, b, friendship_id = _friends(multi_user_e2e)
    url = _schedule_visibility(a)
    assert a.put(url, json={"level": "selected", "allowed_user_ids": ["user-b"]}).status_code == 200

    first, second = run_behind(
        lambda: a.put(url, json={"level": "friends"}),
        lambda: b.delete(f"/v1/friends/{friendship_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text


def test_visibility_change_waiting_behind_friend_removal_succeeds(multi_user_e2e):
    a, b, friendship_id = _friends(multi_user_e2e)
    url = _schedule_visibility(a)
    assert a.put(url, json={"level": "selected", "allowed_user_ids": ["user-b"]}).status_code == 200

    first, second = run_behind(
        lambda: b.delete(f"/v1/friends/{friendship_id}"),
        lambda: a.put(url, json={"level": "friends"}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert a.get(url).json()["allowed_user_ids"] == []
