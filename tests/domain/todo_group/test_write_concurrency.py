"""PostgreSQL에서 할 일 그룹을 쓰는 요청이 그 그룹의 삭제와 겹칠 때
(PATCH·DELETE /v1/todos/groups/{group_id}, 할 일을 그 그룹에 넣는 POST·PATCH /v1/todos)

그룹 삭제는 그룹 행을 FOR UPDATE로, 그룹 수정은 FOR NO KEY UPDATE로 잠그고 다시 확인한다. 할 일을 그룹에 넣는 요청은
그룹 행을 FOR KEY SHARE로 잠그고 다시 확인한다.

- 같은 그룹을 두 번 지우면 나중 것은 기다렸다가 404 TodoGroupNotFoundError다
- 그룹 삭제가 진행 중이면 그룹 수정, 할 일 만들기·옮기기는 기다렸다가 404 TodoGroupNotFoundError다
- 할 일 만들기가 진행 중이면 그룹 삭제는 기다렸다가 그 할 일까지 기본 그룹으로 옮기고 200이다

도구는 tests/concurrency.py
"""
import pytest

from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _post(client, path: str, body: dict) -> dict:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _make_group(client) -> str:
    return _post(client, "/v1/todos/groups", {"name": "그룹", "color": "#3366FF"})["id"]


def test_second_delete_waits_and_is_not_found(e2e_client):
    url = f"/v1/todos/groups/{_make_group(e2e_client)}"

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TodoGroupNotFoundError"


def _update_group(client, group_id: str):
    return lambda: client.patch(f"/v1/todos/groups/{group_id}", json={"name": "바꾼 이름"})


def _create_todo(client, group_id: str):
    return lambda: client.post("/v1/todos", json={"title": "새 할 일", "todo_group_id": group_id})


def _move_todo(client, group_id: str):
    todo_id = _post(client, "/v1/todos", {"title": "옮길 할 일"})["id"]
    return lambda: client.patch(f"/v1/todos/{todo_id}", json={"todo_group_id": group_id})


@pytest.mark.parametrize("prepare", [_update_group, _create_todo, _move_todo])
def test_write_waiting_behind_delete_is_not_found(e2e_client, prepare):
    group_id = _make_group(e2e_client)
    request = prepare(e2e_client, group_id)

    first, second = run_behind(lambda: e2e_client.delete(f"/v1/todos/groups/{group_id}"), request)

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TodoGroupNotFoundError"


def test_delete_waiting_behind_todo_creation_moves_it_to_default(e2e_client):
    group_id = _make_group(e2e_client)
    default_id = next(g["id"] for g in e2e_client.get("/v1/todos/groups").json() if g["is_default"])

    first, second = run_behind(
        lambda: e2e_client.post("/v1/todos", json={"title": "새 할 일", "todo_group_id": group_id}),
        lambda: e2e_client.delete(f"/v1/todos/groups/{group_id}"),
    )

    assert first.status_code == 201
    assert second.status_code == 200, second.text
    assert e2e_client.get(f"/v1/todos/{first.json()['id']}").json()["todo_group_id"] == default_id
