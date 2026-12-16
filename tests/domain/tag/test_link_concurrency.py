"""PostgreSQL에서 태그 삭제가 그 태그를 단 할 일·일정·타이머를 쓰는 요청과 겹칠 때
(DELETE /v1/tags/{tag_id}와 할 일·일정·타이머의 PATCH·DELETE)

태그와 할 일·일정·타이머의 연결은 DB가 지운다(ON DELETE CASCADE). 할 일·일정·타이머를 지울 때 ORM이 연결을 따로
지우지 않고, 태그를 바꿀 때는 연결을 한 DELETE 문으로 지운다. 연결을 만들 때는 태그 행을 FOR KEY SHARE로 잠그고
다시 확인한다.

- 태그 삭제가 진행 중이어도 그 태그를 단 항목의 삭제와 다른 태그로 바꾸기는 기다렸다가 200이다
- 지우는 중인 태그를 달려는 요청은 기다렸다가 404 TagNotFoundError다
- 할 일 마감으로 만드는 투영 일정과 일정에서 만드는 할 일은 그사이 지워진 태그를 빼고 태그를 받는다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.tag import ScheduleTag, TodoTag
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _post(client, path: str, body: dict) -> str:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_tags(client) -> tuple[str, str]:
    group_id = _post(client, "/v1/tags/groups", {"name": "그룹", "color": "#FF5733"})
    return (
        _post(client, "/v1/tags", {"name": "지울 태그", "color": "#FF5733", "group_id": group_id}),
        _post(client, "/v1/tags", {"name": "남는 태그", "color": "#FF5733", "group_id": group_id}),
    )


def _make_todo(client, tag_ids: list[str]) -> str:
    return f"/v1/todos/{_post(client, '/v1/todos', {'title': '할 일', 'tag_ids': tag_ids})}"


def _make_schedule(client, tag_ids: list[str]) -> str:
    return "/v1/schedules/" + _post(client, "/v1/schedules", {
        "title": "일정", "start_time": "2030-01-01T10:00:00Z", "end_time": "2030-01-01T11:00:00Z", "tag_ids": tag_ids,
    })


def _make_timer(client, tag_ids: list[str]) -> str:
    return "/v1/timers/" + _post(client, "/v1/timers", {"title": "타이머", "allocated_duration": 1800, "tag_ids": tag_ids})


@pytest.mark.parametrize("make", [_make_todo, _make_schedule, _make_timer])
@pytest.mark.parametrize("write", [
    pytest.param(lambda client, url, kept: client.delete(url), id="delete"),
    pytest.param(lambda client, url, kept: client.patch(url, json={"tag_ids": [kept]}), id="retag"),
])
def test_write_waiting_behind_tag_delete_succeeds(e2e_client, make, write):
    deleted, kept = _make_tags(e2e_client)
    url = make(e2e_client, [deleted, kept])

    first, second = run_behind(lambda: e2e_client.delete(f"/v1/tags/{deleted}"), lambda: write(e2e_client, url, kept))

    assert first.status_code == 200
    assert second.status_code == 200, second.text


@pytest.mark.parametrize("make", [_make_todo, _make_schedule, _make_timer])
def test_linking_a_tag_waiting_behind_its_delete_is_not_found(e2e_client, make):
    deleted, kept = _make_tags(e2e_client)
    url = make(e2e_client, [kept])

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/tags/{deleted}"),
        lambda: e2e_client.patch(url, json={"tag_ids": [kept, deleted]}),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TagNotFoundError"


def test_projection_waiting_behind_tag_delete_gets_the_remaining_tags(e2e_client):
    deleted, kept = _make_tags(e2e_client)
    url = _make_todo(e2e_client, [deleted, kept])

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/tags/{deleted}"),
        lambda: e2e_client.patch(url, json={"deadline": "2030-01-01T10:00:00Z"}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    with Session(_session_manager.engine) as session:
        assert [str(tag_id) for tag_id in session.exec(select(ScheduleTag.tag_id)).all()] == [kept]


def test_todo_from_schedule_waiting_behind_tag_delete_gets_the_remaining_tags(e2e_client):
    deleted, kept = _make_tags(e2e_client)
    url = _make_schedule(e2e_client, [deleted, kept])

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/tags/{deleted}"),
        lambda: e2e_client.post(f"{url}/todo"),
    )

    assert first.status_code == 200
    assert second.status_code == 201, second.text
    with Session(_session_manager.engine) as session:
        assert [str(tag_id) for tag_id in session.exec(select(TodoTag.tag_id)).all()] == [kept]
