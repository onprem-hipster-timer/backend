"""PostgreSQL에서 타이머를 할 일·일정에 연결하는 요청이 그 할 일·일정의 삭제와 겹칠 때
(POST /v1/timers, PATCH /v1/timers/{id}의 todo_id·schedule_id)

연결할 할 일·일정 행을 공유 잠금으로 잡고 다시 확인한다(만들 때는 FOR SHARE, 이미 타이머를 잠근 수정은 FOR KEY SHARE).

- 타이머를 만들거나 옮겨 연결하는 요청이 앞서면 정책 없는 삭제는 기다렸다가 그 타이머를 보고 422 LinkedTimerPolicyRequiredError다
- 삭제가 앞서면 연결하는 요청(만들기·수정)은 기다렸다가 404 TodoNotFoundError·ScheduleNotFoundError다
- 두 타이머의 할 일을 서로 바꿔 연결해도, 자식 할 일의 타이머를 부모로 옮기는 중에 부모를 지워도 교착하지 않는다

도구는 tests/concurrency.py
"""
import pytest

from app.crud import todo as todo_crud
from tests.concurrency import POSTGRES_ONLY, run_behind, run_paused

pytestmark = POSTGRES_ONLY


def _post(client, path: str, body: dict) -> str:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_todo(client) -> tuple[str, str]:
    return "todo_id", _post(client, "/v1/todos", {"title": "할 일"})


def _make_schedule(client) -> tuple[str, str]:
    return "schedule_id", _post(client, "/v1/schedules", {
        "title": "일정", "start_time": "2030-01-01T10:00:00Z", "end_time": "2030-01-01T11:00:00Z",
    })


def _owner_url(field: str, owner_id: str) -> str:
    return f"/v1/{'todos' if field == 'todo_id' else 'schedules'}/{owner_id}"


def _create_linked(client, field: str, owner_id: str):
    return lambda: client.post("/v1/timers", json={"title": "타이머", "allocated_duration": 1800, field: owner_id})


def _relink(client, field: str, owner_id: str):
    timer_id = _post(client, "/v1/timers", {"title": "타이머", "allocated_duration": 1800})
    return lambda: client.patch(f"/v1/timers/{timer_id}", json={field: owner_id})


@pytest.mark.parametrize("make", [_make_todo, _make_schedule])
@pytest.mark.parametrize("prepare", [_create_linked, _relink])
def test_delete_waiting_behind_new_link_needs_policy(e2e_client, make, prepare):
    field, owner_id = make(e2e_client)
    request = prepare(e2e_client, field, owner_id)

    first, second = run_behind(request, lambda: e2e_client.delete(_owner_url(field, owner_id)))

    assert first.status_code in (200, 201), first.text
    assert second.status_code == 422, second.text
    assert second.json()["error_type"] == "LinkedTimerPolicyRequiredError"
    assert e2e_client.get(f"/v1/timers/{first.json()['id']}").json()[field] == owner_id


@pytest.mark.parametrize("make, error_type", [
    (_make_todo, "TodoNotFoundError"),
    (_make_schedule, "ScheduleNotFoundError"),
])
@pytest.mark.parametrize("link", [
    pytest.param(lambda client, timer_id, body: client.post(
        "/v1/timers", json={"title": "타이머", "allocated_duration": 1800, **body}), id="create"),
    pytest.param(lambda client, timer_id, body: client.patch(f"/v1/timers/{timer_id}", json=body), id="update"),
])
def test_link_waiting_behind_delete_is_not_found(e2e_client, make, error_type, link):
    field, owner_id = make(e2e_client)
    timer_id = _post(e2e_client, "/v1/timers", {"title": "다른 타이머", "allocated_duration": 1800})

    first, second = run_behind(
        lambda: e2e_client.delete(_owner_url(field, owner_id)),
        lambda: link(e2e_client, timer_id, {field: owner_id}),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == error_type


def _timer_todo(client, timer_id: str) -> str | None:
    return client.get(f"/v1/timers/{timer_id}").json()["todo_id"]


def test_relinks_swapping_todos_do_not_deadlock(e2e_client, monkeypatch):
    first_todo = _post(e2e_client, "/v1/todos", {"title": "첫 할 일"})
    second_todo = _post(e2e_client, "/v1/todos", {"title": "둘째 할 일"})
    first_timer = _post(e2e_client, "/v1/timers", {"title": "첫 타이머", "allocated_duration": 1800, "todo_id": first_todo})
    second_timer = _post(e2e_client, "/v1/timers", {"title": "둘째 타이머", "allocated_duration": 1800, "todo_id": second_todo})

    first, second = run_paused(
        monkeypatch, todo_crud, "lock_todo_for_share",
        lambda: e2e_client.patch(f"/v1/timers/{first_timer}", json={"todo_id": second_todo}),
        lambda: e2e_client.patch(f"/v1/timers/{second_timer}", json={"todo_id": first_todo}),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert (_timer_todo(e2e_client, first_timer), _timer_todo(e2e_client, second_timer)) == (second_todo, first_todo)


def test_relink_to_parent_while_parent_is_deleted_does_not_deadlock(e2e_client, monkeypatch):
    parent = _post(e2e_client, "/v1/todos", {"title": "부모"})
    child = _post(e2e_client, "/v1/todos", {"title": "자식", "parent_id": parent})
    timer = _post(e2e_client, "/v1/timers", {"title": "타이머", "allocated_duration": 1800, "todo_id": child})

    first, second = run_paused(
        monkeypatch, todo_crud, "lock_todo_for_share",
        lambda: e2e_client.patch(f"/v1/timers/{timer}", json={"todo_id": parent}),
        lambda: e2e_client.delete(f"/v1/todos/{parent}"),
    )

    assert first.status_code == 200, first.text
    assert second.status_code == 422, second.text
    assert second.json()["error_type"] == "LinkedTimerPolicyRequiredError"
    assert _timer_todo(e2e_client, timer) == parent
    assert e2e_client.get(f"/v1/todos/{child}").json()["parent_id"] == parent
