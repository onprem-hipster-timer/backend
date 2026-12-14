"""
Todo의 schedule_id E2E 테스트

schedule_id로 Todo를 이미 있는 내 일정에 연결한다. 새 일정은 만들지 않고, 연결한 일정이
deadline으로 만든 투영과 똑같이 동작한다 (deadline = 일정의 시작 시각).
"""
from uuid import uuid4

import pytest

START = "2026-03-10T09:00:00Z"
END = "2026-03-10T11:00:00Z"  # 투영의 초기 길이(1시간)와 다른 길이
OTHER_START = "2026-04-01T15:00:00Z"
RANGE = {"start_date": "2026-01-01T00:00:00Z", "end_date": "2027-01-01T00:00:00Z"}


def _schedule(client, **overrides) -> dict:
    body = {"title": "치과 예약", "description": "스케일링", "start_time": START, "end_time": END, **overrides}
    response = client.post("/v1/schedules", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _todo(client, **body) -> dict:
    response = client.post("/v1/todos", json={"title": "치과 가기", **body})
    assert response.status_code == 201, response.text
    return response.json()


def _get_schedule(client, schedule_id) -> dict:
    response = client.get(f"/v1/schedules/{schedule_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _get_todo(client, todo_id) -> dict:
    response = client.get(f"/v1/todos/{todo_id}")
    assert response.status_code == 200, response.text
    return response.json()


def _all_schedules(client) -> list[dict]:
    response = client.get("/v1/schedules", params=RANGE)
    assert response.status_code == 200, response.text
    return response.json()


def _schedule_fields(schedule: dict) -> dict:
    """연결해도 바뀌지 않아야 하는 일정 필드"""
    keys = ("title", "description", "start_time", "end_time", "visibility_level", "state")
    return {key: schedule.get(key) for key in keys} | {"tags": sorted(t["id"] for t in schedule["tags"])}


def _error_body(response) -> dict:
    """요청마다 달라지는 값(error_id·timestamp·path)을 뺀 오류 본문"""
    body = response.json()
    for key in ("error_id", "timestamp", "path"):
        body.pop(key, None)
    return body


def _tag(client) -> str:
    group_id = client.post("/v1/tags/groups", json={"name": "건강", "color": "#00AA00"}).json()["id"]
    return client.post("/v1/tags", json={"name": "병원", "color": "#00FF00", "group_id": group_id}).json()["id"]


# ============================================================
# 연결
# ============================================================

@pytest.mark.e2e
def test_create_with_schedule_id_links_existing_schedule(e2e_client):
    """만들 때 schedule_id를 주면 그 일정이 연결되고, 일정은 그대로이며 새 일정은 생기지 않는다"""
    schedule = _schedule(e2e_client, tag_ids=[_tag(e2e_client)])
    e2e_client.put(f"/v1/visibility/schedule/{schedule['id']}", json={"level": "public"})
    before = _get_schedule(e2e_client, schedule["id"])

    todo = _todo(e2e_client, title="다른 제목", description="다른 설명", schedule_id=schedule["id"])

    assert todo["deadline"] == schedule["start_time"]
    assert todo["status"] == "SCHEDULED"
    assert [s["id"] for s in todo["schedules"]] == [schedule["id"]]

    after = _get_schedule(e2e_client, schedule["id"])
    assert after["source_todo_id"] == todo["id"]
    assert _schedule_fields(after) == _schedule_fields(before)
    assert before["visibility_level"] == "public"
    assert [s["id"] for s in _all_schedules(e2e_client)] == [schedule["id"]]


@pytest.mark.e2e
def test_update_links_unlinked_todo(e2e_client):
    """마감 없는 Todo에 schedule_id를 주면 연결되고 SCHEDULED가 된다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client)
    assert todo["status"] == "UNSCHEDULED"

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["deadline"] == schedule["start_time"]
    assert data["status"] == "SCHEDULED"
    assert [s["id"] for s in data["schedules"]] == [schedule["id"]]
    after = _get_schedule(e2e_client, schedule["id"])
    assert after["source_todo_id"] == todo["id"]
    assert _schedule_fields(after) == _schedule_fields(schedule)
    assert len(_all_schedules(e2e_client)) == 1


@pytest.mark.e2e
def test_update_with_title_and_schedule_id_applies_title_to_linked_schedule(e2e_client):
    """같은 요청에서 바꾼 제목은 새로 연결한 일정에 반영된다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "title": "치과 정기 검진"}
    )

    assert response.status_code == 200, response.text
    assert _get_schedule(e2e_client, schedule["id"])["title"] == "치과 정기 검진"


@pytest.mark.e2e
def test_todo_with_deadline_but_no_schedule_links_existing_schedule(e2e_client):
    """일정을 지우고 마감만 남은 Todo도 연결되고, deadline은 일정의 시작 시각이 된다"""
    todo = _todo(e2e_client, deadline=OTHER_START)
    projection_id = todo["schedules"][0]["id"]
    e2e_client.delete(f"/v1/schedules/{projection_id}", params={"source_todo_policy": "keep_deadline"})
    kept = _get_todo(e2e_client, todo["id"])
    assert kept["deadline"] is not None and kept["schedules"] == []
    schedule = _schedule(e2e_client)

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["deadline"] == schedule["start_time"]
    assert data["status"] == "SCHEDULED"
    assert [s["id"] for s in data["schedules"]] == [schedule["id"]]
    assert len(_all_schedules(e2e_client)) == 1


# ============================================================
# 연결할 수 없는 일정
# ============================================================

@pytest.mark.e2e
def test_other_users_schedule_is_not_found_like_missing_schedule(multi_user_e2e):
    """다른 사용자의 일정은 없는 일정과 같은 404이고, 아무것도 바뀌지 않는다"""
    owner = multi_user_e2e.as_user("owner")
    me = multi_user_e2e.as_user("me")
    schedule = _schedule(owner)
    todo = _todo(me)

    others = me.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})
    missing = me.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": str(uuid4())})

    assert others.status_code == missing.status_code == 404
    assert _error_body(others) == _error_body(missing)
    assert others.json()["error_type"] == "ScheduleNotFoundError"
    assert _get_schedule(owner, schedule["id"])["source_todo_id"] is None
    assert _get_todo(me, todo["id"])["status"] == "UNSCHEDULED"

    created = me.post("/v1/todos", json={"title": "치과 가기", "schedule_id": schedule["id"]})
    assert created.status_code == 404
    assert _error_body(created) == _error_body(missing)


@pytest.mark.e2e
def test_schedule_shared_with_me_is_not_found(multi_user_e2e):
    """공유받아 볼 수 있는 일정도 내 일정이 아니면 404이다"""
    owner = multi_user_e2e.as_user("owner")
    me = multi_user_e2e.as_user("me")
    schedule = _schedule(owner)
    owner.put(f"/v1/visibility/schedule/{schedule['id']}", json={"level": "public"})
    assert me.get(f"/v1/schedules/{schedule['id']}").status_code == 200

    response = me.post("/v1/todos", json={"title": "치과 가기", "schedule_id": schedule["id"]})

    assert response.status_code == 404
    assert response.json()["error_type"] == "ScheduleNotFoundError"
    assert me.get("/v1/todos").json() == []
    assert _get_schedule(owner, schedule["id"])["source_todo_id"] is None


@pytest.mark.e2e
def test_recurring_schedule_is_rejected(e2e_client):
    schedule = _schedule(e2e_client, recurrence_rule="FREQ=WEEKLY;BYDAY=TU")
    todo = _todo(e2e_client)

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})

    assert response.status_code == 422
    assert response.json()["error_type"] == "RecurringScheduleCannotLinkTodoError"
    assert _get_todo(e2e_client, todo["id"])["deadline"] is None
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] is None


@pytest.mark.e2e
def test_schedule_linked_to_another_todo_is_rejected(e2e_client):
    """다른 Todo와 연결된 일정은 400이고, 두 Todo와 일정 모두 그대로다"""
    first = _todo(e2e_client, deadline=START)
    schedule_id = first["schedules"][0]["id"]
    second = _todo(e2e_client, title="다른 할 일", deadline=OTHER_START)
    second_schedule_id = second["schedules"][0]["id"]

    response = e2e_client.patch(
        f"/v1/todos/{second['id']}", json={"schedule_id": schedule_id, "linked_schedule_policy": "delete"}
    )

    assert response.status_code == 400
    assert response.json()["error_type"] == "ScheduleAlreadyLinkedToTodoError"
    assert _get_schedule(e2e_client, schedule_id)["source_todo_id"] == first["id"]
    assert _get_schedule(e2e_client, second_schedule_id)["source_todo_id"] == second["id"]
    assert _get_todo(e2e_client, second["id"])["deadline"] == second["deadline"]

    created = e2e_client.post("/v1/todos", json={"title": "세 번째", "schedule_id": schedule_id})
    assert created.status_code == 400
    assert len(e2e_client.get("/v1/todos").json()) == 2


# ============================================================
# 요청 검증
# ============================================================

@pytest.mark.e2e
def test_schedule_id_with_deadline_is_rejected(e2e_client):
    """deadline은 연결한 일정에서 오므로 schedule_id와 함께 보낼 수 없다 (값이든 null이든)"""
    schedule = _schedule(e2e_client)
    created = e2e_client.post(
        "/v1/todos", json={"title": "치과 가기", "schedule_id": schedule["id"], "deadline": OTHER_START}
    )
    assert created.status_code == 422
    assert e2e_client.get("/v1/todos").json() == []

    todo = _todo(e2e_client)
    for deadline in (OTHER_START, None):
        response = e2e_client.patch(
            f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "deadline": deadline}
        )
        assert response.status_code == 422
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] is None


@pytest.mark.e2e
def test_null_schedule_id_on_update_is_rejected(e2e_client):
    """연결 해제는 deadline: null로만 한다"""
    todo = _todo(e2e_client, deadline=START)

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": None})

    assert response.status_code == 422
    assert _get_todo(e2e_client, todo["id"])["schedules"] == todo["schedules"]


@pytest.mark.e2e
def test_explicit_status_must_match_link(e2e_client):
    """schedule_id를 주면 연결되는 것으로 보고 status를 검사한다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client)

    created = e2e_client.post(
        "/v1/todos", json={"title": "치과 가기", "schedule_id": schedule["id"], "status": "UNSCHEDULED"}
    )
    assert created.status_code == 422
    assert created.json()["error_type"] == "TodoStatusLinkageMismatchError"
    rejected = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "status": "UNSCHEDULED"}
    )
    assert rejected.status_code == 422
    assert rejected.json()["error_type"] == "TodoStatusLinkageMismatchError"
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] is None

    accepted = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "status": "SCHEDULED"}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["status"] == "SCHEDULED"


@pytest.mark.e2e
def test_done_todo_stays_done_when_linked(e2e_client):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, status="DONE")

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "DONE"
    assert response.json()["deadline"] == schedule["start_time"]
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] == todo["id"]


@pytest.mark.e2e
def test_create_done_todo_with_schedule_id(e2e_client):
    schedule = _schedule(e2e_client)

    todo = _todo(e2e_client, schedule_id=schedule["id"], status="DONE")

    assert todo["status"] == "DONE"
    assert [s["id"] for s in todo["schedules"]] == [schedule["id"]]


# ============================================================
# 이미 연결된 일정이 있을 때
# ============================================================

@pytest.mark.e2e
def test_replacing_link_without_policy_is_rejected(e2e_client):
    """다른 일정이 연결돼 있으면 linked_schedule_policy가 필요하고, 없으면 아무것도 바뀌지 않는다"""
    todo = _todo(e2e_client, deadline=OTHER_START)
    old_id = todo["schedules"][0]["id"]
    schedule = _schedule(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "title": "바뀌면 안 되는 제목"}
    )

    assert response.status_code == 422
    assert response.json()["error_type"] == "LinkedSchedulePolicyRequiredError"
    after = _get_todo(e2e_client, todo["id"])
    assert after["title"] == todo["title"]
    assert after["deadline"] == todo["deadline"]
    assert [s["id"] for s in after["schedules"]] == [old_id]
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] is None


@pytest.mark.e2e
def test_replacing_link_with_delete_policy_deletes_old_schedule(e2e_client):
    todo = _todo(e2e_client, deadline=OTHER_START)
    old_id = todo["schedules"][0]["id"]
    timer = e2e_client.post("/v1/timers", json={"schedule_id": old_id, "allocated_duration": 600}).json()
    schedule = _schedule(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "linked_schedule_policy": "delete"}
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["deadline"] == schedule["start_time"]
    assert [s["id"] for s in data["schedules"]] == [schedule["id"]]
    assert e2e_client.get(f"/v1/schedules/{old_id}").status_code == 404
    assert e2e_client.get(f"/v1/timers/{timer['id']}").json()["schedule_id"] is None
    assert [s["id"] for s in _all_schedules(e2e_client)] == [schedule["id"]]


@pytest.mark.e2e
def test_replacing_link_with_unlink_policy_keeps_old_schedule(e2e_client):
    todo = _todo(e2e_client, deadline=OTHER_START)
    old_id = todo["schedules"][0]["id"]
    schedule = _schedule(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "linked_schedule_policy": "unlink"}
    )

    assert response.status_code == 200, response.text
    assert [s["id"] for s in response.json()["schedules"]] == [schedule["id"]]
    old = _get_schedule(e2e_client, old_id)
    assert old["source_todo_id"] is None
    assert old["start_time"] == todo["schedules"][0]["start_time"]


@pytest.mark.e2e
def test_policy_without_previous_link_is_ignored(e2e_client):
    """연결된 일정이 없으면 정책을 보내도 그대로 연결된다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "linked_schedule_policy": "delete"}
    )

    assert response.status_code == 200, response.text
    assert [s["id"] for s in response.json()["schedules"]] == [schedule["id"]]
    assert _schedule_fields(_get_schedule(e2e_client, schedule["id"])) == _schedule_fields(schedule)


@pytest.mark.e2e
def test_relinking_same_schedule_changes_nothing(e2e_client):
    """이미 이 Todo에 연결된 일정을 다시 보내면 정책 없이 200이고 그대로다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"]})

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["deadline"] == todo["deadline"]
    assert data["status"] == todo["status"]
    assert data["schedules"] == todo["schedules"]
    assert len(_all_schedules(e2e_client)) == 1


# ============================================================
# 연결한 뒤의 동작 (투영과 같음)
# ============================================================

@pytest.mark.e2e
def test_linked_schedule_time_change_moves_deadline(e2e_client):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    moved = e2e_client.patch(
        f"/v1/schedules/{schedule['id']}", json={"start_time": OTHER_START, "end_time": "2026-04-01T17:00:00Z"}
    )

    assert moved.status_code == 200, moved.text
    assert _get_todo(e2e_client, todo["id"])["deadline"] == moved.json()["start_time"]


@pytest.mark.e2e
def test_deadline_change_moves_linked_schedule_and_keeps_its_length(e2e_client):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    response = e2e_client.patch(f"/v1/todos/{todo['id']}", json={"deadline": OTHER_START})

    assert response.status_code == 200, response.text
    [linked] = _all_schedules(e2e_client)
    assert linked["id"] == schedule["id"]
    assert linked["start_time"] == response.json()["deadline"]
    assert linked["end_time"].startswith("2026-04-01T17:00:00")


@pytest.mark.e2e
def test_title_change_syncs_to_linked_schedule(e2e_client):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    e2e_client.patch(f"/v1/todos/{todo['id']}", json={"title": "치과 재진"})

    assert _get_schedule(e2e_client, schedule["id"])["title"] == "치과 재진"


@pytest.mark.e2e
@pytest.mark.parametrize("policy", ["unlink", "delete"])
def test_clearing_deadline_applies_policy_to_linked_schedule(e2e_client, policy):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])
    assert e2e_client.patch(f"/v1/todos/{todo['id']}", json={"deadline": None}).status_code == 422

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"deadline": None, "linked_schedule_policy": policy}
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "UNSCHEDULED"
    assert response.json()["schedules"] == []
    remaining = e2e_client.get(f"/v1/schedules/{schedule['id']}")
    if policy == "unlink":
        assert remaining.json()["source_todo_id"] is None
    else:
        assert remaining.status_code == 404


@pytest.mark.e2e
def test_deleting_linked_todo_requires_policy(e2e_client):
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    assert e2e_client.delete(f"/v1/todos/{todo['id']}").status_code == 422

    response = e2e_client.delete(f"/v1/todos/{todo['id']}", params={"linked_schedule_policy": "unlink"})

    assert response.status_code == 200
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] is None


# ============================================================
# 경계
# ============================================================

@pytest.mark.e2e
def test_create_with_null_schedule_id_makes_plain_todo(e2e_client):
    todo = _todo(e2e_client, schedule_id=None)

    assert todo["status"] == "UNSCHEDULED"
    assert todo["schedules"] == []


@pytest.mark.e2e
def test_create_with_schedule_id_and_null_deadline_links(e2e_client):
    schedule = _schedule(e2e_client)

    todo = _todo(e2e_client, schedule_id=schedule["id"], deadline=None)

    assert todo["deadline"] == schedule["start_time"]
    assert [s["id"] for s in todo["schedules"]] == [schedule["id"]]


@pytest.mark.e2e
def test_malformed_schedule_id_is_rejected(e2e_client):
    todo = _todo(e2e_client)

    assert e2e_client.post("/v1/todos", json={"title": "치과 가기", "schedule_id": "1"}).status_code == 422
    assert e2e_client.patch(f"/v1/todos/{todo['id']}", json={"schedule_id": "1"}).status_code == 422
    assert len(e2e_client.get("/v1/todos").json()) == 1


@pytest.mark.e2e
def test_create_with_recurring_schedule_leaves_no_todo(e2e_client):
    schedule = _schedule(e2e_client, recurrence_rule="FREQ=WEEKLY;BYDAY=TU")

    response = e2e_client.post("/v1/todos", json={"title": "치과 가기", "schedule_id": schedule["id"]})

    assert response.status_code == 422
    assert e2e_client.get("/v1/todos").json() == []


@pytest.mark.e2e
def test_relinking_same_schedule_with_policy_keeps_it(e2e_client):
    """같은 일정을 다시 보내며 정책을 붙여도 그 일정은 지워지지 않는다"""
    schedule = _schedule(e2e_client)
    todo = _todo(e2e_client, schedule_id=schedule["id"])

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}", json={"schedule_id": schedule["id"], "linked_schedule_policy": "delete"}
    )

    assert response.status_code == 200, response.text
    assert [s["id"] for s in response.json()["schedules"]] == [schedule["id"]]
    assert _get_schedule(e2e_client, schedule["id"])["source_todo_id"] == todo["id"]


@pytest.mark.e2e
def test_replacing_link_with_title_changes_only_new_schedule(e2e_client):
    """일정을 바꿔 연결하며 보낸 제목과 태그는 새 일정에만 반영된다"""
    todo = _todo(e2e_client, deadline=OTHER_START)
    old_id = todo["schedules"][0]["id"]
    schedule = _schedule(e2e_client)
    tag_id = _tag(e2e_client)

    response = e2e_client.patch(
        f"/v1/todos/{todo['id']}",
        json={
            "schedule_id": schedule["id"],
            "linked_schedule_policy": "unlink",
            "title": "치과 정기 검진",
            "tag_ids": [tag_id],
        },
    )

    assert response.status_code == 200, response.text
    old = _get_schedule(e2e_client, old_id)
    assert old["title"] == todo["title"] and old["tags"] == []
    new = _get_schedule(e2e_client, schedule["id"])
    assert new["title"] == "치과 정기 검진"
    assert [t["id"] for t in new["tags"]] == [tag_id]


@pytest.mark.e2e
def test_unlinked_schedule_can_be_linked_to_another_todo(e2e_client):
    schedule = _schedule(e2e_client)
    first = _todo(e2e_client, schedule_id=schedule["id"])
    e2e_client.patch(f"/v1/todos/{first['id']}", json={"deadline": None, "linked_schedule_policy": "unlink"})

    second = _todo(e2e_client, title="다른 할 일", schedule_id=schedule["id"])

    assert [s["id"] for s in second["schedules"]] == [schedule["id"]]
    assert _get_todo(e2e_client, first["id"])["schedules"] == []
    assert len(_all_schedules(e2e_client)) == 1


@pytest.mark.e2e
def test_schedule_linked_by_schedule_id_cannot_create_another_todo(e2e_client):
    schedule = _schedule(e2e_client)
    _todo(e2e_client, schedule_id=schedule["id"])

    response = e2e_client.post(f"/v1/schedules/{schedule['id']}/todo")

    assert response.status_code == 400
    assert len(e2e_client.get("/v1/todos").json()) == 1
