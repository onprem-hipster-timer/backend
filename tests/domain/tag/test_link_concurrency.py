"""PostgreSQL에서 태그 삭제가 그 태그를 단 할 일·일정·타이머를 쓰는 요청과 겹칠 때
(DELETE /v1/tags/{tag_id}와 할 일·일정·타이머의 PATCH·DELETE)

태그와 할 일·일정·타이머의 연결은 DB가 지운다(ON DELETE CASCADE). 할 일·일정·타이머를 지울 때 ORM이 연결을 따로
지우지 않고, 태그를 바꿀 때는 연결을 한 DELETE 문으로 지운다.

- 태그 삭제가 진행 중이어도 그 태그를 단 항목의 삭제와 다른 태그로 바꾸기는 기다렸다가 200이다

도구는 tests/concurrency.py
"""
import pytest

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
