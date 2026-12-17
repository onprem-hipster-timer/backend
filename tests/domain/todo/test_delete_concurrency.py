"""PostgreSQL에서 할 일 삭제가 같은 할 일을 쓰는 요청과 겹칠 때 (DELETE /v1/todos/{todo_id})

할 일 삭제는 할 일 행을 잠그고 읽는다. 같은 할 일의 수정·삭제와 공개 범위 쓰기는 차례로 일어나고, 삭제는 앞 요청이
커밋한 상태를 보고 판단한다.

- 같은 할 일을 두 번 지우면 나중 것은 기다렸다가 404 TodoNotFoundError다
- 마감을 넣는 수정이 진행 중이면 정책 없는 삭제는 기다렸다가 422 LinkedSchedulePolicyRequiredError이고 할 일과 투영 일정이 남는다
- 공개 범위 PUT이 진행 중이면 삭제는 기다렸다가 그 설정까지 지운다
- 삭제가 진행 중인 할 일을 부모로 삼는 만들기·수정은 기다렸다가 400 TodoInvalidParentError다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.schedule import Schedule
from app.models.visibility import ResourceVisibility
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _make_todo(client, **fields) -> str:
    response = client.post("/v1/todos", json={"title": "할 일", **fields})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_second_delete_waits_and_is_not_found(e2e_client):
    todo_id = _make_todo(e2e_client, deadline="2030-01-01T10:00:00Z")
    url = f"/v1/todos/{todo_id}?linked_schedule_policy=delete"

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TodoNotFoundError"
    with Session(_session_manager.engine) as session:
        assert session.exec(select(Schedule).where(Schedule.title == "할 일")).all() == []


def test_delete_waiting_behind_deadline_needs_policy(e2e_client):
    todo_id = _make_todo(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.patch(f"/v1/todos/{todo_id}", json={"deadline": "2030-01-01T10:00:00Z"}),
        lambda: e2e_client.delete(f"/v1/todos/{todo_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 422, second.text
    assert second.json()["error_type"] == "LinkedSchedulePolicyRequiredError"
    assert e2e_client.get(f"/v1/todos/{todo_id}").status_code == 200
    with Session(_session_manager.engine) as session:
        assert len(session.exec(select(Schedule).where(Schedule.source_todo_id == todo_id)).all()) == 1


def test_delete_waiting_behind_visibility_put_removes_the_setting(e2e_client):
    todo_id = _make_todo(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.put(f"/v1/visibility/todo/{todo_id}", json={"level": "public"}),
        lambda: e2e_client.delete(f"/v1/todos/{todo_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    with Session(_session_manager.engine) as session:
        assert session.exec(select(ResourceVisibility).where(ResourceVisibility.resource_id == todo_id)).all() == []


def _create_child(client, parent_id: str):
    return lambda: client.post("/v1/todos", json={"title": "자식", "parent_id": parent_id})


def _move_child(client, parent_id: str):
    child_id = _make_todo(client, title="자식")
    return lambda: client.patch(f"/v1/todos/{child_id}", json={"parent_id": parent_id})


@pytest.mark.parametrize("prepare", [_create_child, _move_child])
def test_child_waiting_behind_parent_delete_is_rejected(e2e_client, prepare):
    parent_id = _make_todo(e2e_client)
    request = prepare(e2e_client, parent_id)

    first, second = run_behind(lambda: e2e_client.delete(f"/v1/todos/{parent_id}"), request)

    assert first.status_code == 200
    assert second.status_code == 400, second.text
    assert second.json()["error_type"] == "TodoInvalidParentError"
