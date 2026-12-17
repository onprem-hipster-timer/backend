"""PostgreSQL에서 같은 태그 그룹의 태그·그룹을 쓰는 요청이 겹칠 때
(POST·PATCH·DELETE /v1/tags, PATCH·DELETE /v1/tags/groups/{group_id})

태그 그룹 행이 그 그룹과 태그를 쓰는 요청의 차례를 정한다. 그룹 삭제는 그룹 행을 FOR UPDATE로, 그룹 수정과 태그
만들기·수정·삭제는 FOR NO KEY UPDATE로 잠그고 다시 확인한다.

- 같은 태그·그룹을 두 번 지우면 나중 것은 기다렸다가 404 TagNotFoundError·TagGroupNotFoundError다
- 지우는 중인 태그·그룹을 고치거나, 지우는 중인 그룹에 태그를 만들거나 그 그룹의 태그를 지우면 기다렸다가 404다
- 그룹의 마지막 두 태그를 함께 지우면 나중 삭제가 앞 삭제를 보고 그룹을 지운다
- 그룹에 태그를 만드는 중이면 마지막 태그 삭제는 기다렸다가 그룹을 남긴다

도구는 tests/concurrency.py
"""
import pytest

from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _post(client, path: str, body: dict) -> str:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_group(client) -> str:
    return _post(client, "/v1/tags/groups", {"name": "그룹", "color": "#FF5733"})


def _make_tag(client, group_id: str, name: str = "태그") -> str:
    return _post(client, "/v1/tags", {"name": name, "color": "#FF5733", "group_id": group_id})


def test_second_tag_delete_waits_and_is_not_found(e2e_client):
    group_id = _make_group(e2e_client)
    _make_tag(e2e_client, group_id, "남는 태그")
    url = f"/v1/tags/{_make_tag(e2e_client, group_id)}"

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TagNotFoundError"


def test_second_group_delete_waits_and_is_not_found(e2e_client):
    group_id = _make_group(e2e_client)
    _make_tag(e2e_client, group_id)
    url = f"/v1/tags/groups/{group_id}"

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TagGroupNotFoundError"


def _update_tag(client, group_id: str, tag_id: str):
    return lambda: client.patch(f"/v1/tags/{tag_id}", json={"name": "바꾼 이름"})


def _delete_tag(client, group_id: str, tag_id: str):
    return lambda: client.delete(f"/v1/tags/{tag_id}")


def _update_group(client, group_id: str, tag_id: str):
    return lambda: client.patch(f"/v1/tags/groups/{group_id}", json={"name": "바꾼 이름"})


def _create_tag(client, group_id: str, tag_id: str):
    return lambda: client.post("/v1/tags", json={"name": "새 태그", "color": "#FF5733", "group_id": group_id})


@pytest.mark.parametrize("prepare, error_type", [
    (_update_tag, "TagNotFoundError"),
    (_delete_tag, "TagNotFoundError"),
    (_update_group, "TagGroupNotFoundError"),
    (_create_tag, "TagGroupNotFoundError"),
])
def test_write_waiting_behind_group_delete_is_not_found(e2e_client, prepare, error_type):
    group_id = _make_group(e2e_client)
    request = prepare(e2e_client, group_id, _make_tag(e2e_client, group_id))

    first, second = run_behind(lambda: e2e_client.delete(f"/v1/tags/groups/{group_id}"), request)

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == error_type


def test_tag_update_waiting_behind_its_delete_is_not_found(e2e_client):
    group_id = _make_group(e2e_client)
    _make_tag(e2e_client, group_id, "남는 태그")
    tag_id = _make_tag(e2e_client, group_id)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/tags/{tag_id}"),
        lambda: e2e_client.patch(f"/v1/tags/{tag_id}", json={"name": "바꾼 이름"}),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TagNotFoundError"


def test_deleting_the_last_two_tags_deletes_the_group(e2e_client):
    group_id = _make_group(e2e_client)
    first_tag = _make_tag(e2e_client, group_id, "하나")
    second_tag = _make_tag(e2e_client, group_id, "둘")

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/tags/{first_tag}"),
        lambda: e2e_client.delete(f"/v1/tags/{second_tag}"),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert e2e_client.get(f"/v1/tags/groups/{group_id}").status_code == 404


def test_last_tag_delete_waiting_behind_tag_creation_keeps_the_group(e2e_client):
    group_id = _make_group(e2e_client)
    tag_id = _make_tag(e2e_client, group_id)

    first, second = run_behind(
        lambda: e2e_client.post("/v1/tags", json={"name": "새 태그", "color": "#FF5733", "group_id": group_id}),
        lambda: e2e_client.delete(f"/v1/tags/{tag_id}"),
    )

    assert first.status_code == 201
    assert second.status_code == 200, second.text
    group = e2e_client.get(f"/v1/tags/groups/{group_id}")
    assert group.status_code == 200
    assert [tag["name"] for tag in group.json()["tags"]] == ["새 태그"]
