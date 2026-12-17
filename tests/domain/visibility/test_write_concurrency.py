"""PostgreSQL에서 같은 리소스의 공개 범위를 바꾸는 요청이 겹칠 때 (PUT·PATCH·DELETE /v1/visibility/{resource_type}/{resource_id})

공개 범위를 바꾸는 요청은 리소스 행을 잠그고 소유자를 확인한다. 같은 리소스의 공개 범위 쓰기와 리소스 삭제는 차례로 일어난다.

- 같은 공개 범위를 두 번 지우면 나중 것도 200이다 (지울 설정이 없을 때와 같다)
- 지우기가 진행 중이면 PUT은 기다렸다가 새 설정을 만든다
- 설정이 없는 리소스에 PUT 둘이 겹치면 둘 다 200이고 나중 것이 남는다
- PATCH 둘의 add_emails는 둘 다 남는다
- 미팅 삭제가 진행 중이면 그 미팅의 공개 범위 쓰기는 기다렸다가 404 VisibilityNotFoundError이고 설정을 남기지 않는다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.visibility import ResourceVisibility
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _make_schedule(client) -> str:
    response = client.post(
        "/v1/schedules",
        json={"title": "공개 범위", "start_time": "2024-01-01T10:00:00Z", "end_time": "2024-01-01T12:00:00Z"},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_meeting(client) -> str:
    response = client.post(
        "/v1/meetings",
        json={
            "title": "공개 범위",
            "start_date": "2024-02-05",
            "end_date": "2024-02-09",
            "timezone": "UTC",
            "mode": "hourly",
            "start_time": "09:00:00",
            "end_time": "18:00:00",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _visibility_rows(resource_id: str) -> list[ResourceVisibility]:
    with Session(_session_manager.engine) as session:
        return list(session.exec(
            select(ResourceVisibility).where(ResourceVisibility.resource_id == resource_id)
        ).all())


def test_second_delete_waits_and_succeeds(e2e_client):
    url = f"/v1/visibility/schedule/{_make_schedule(e2e_client)}"
    assert e2e_client.put(url, json={"level": "public"}).status_code == 200

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 200
    assert e2e_client.get(url).status_code == 404


def test_put_waiting_behind_delete_creates_the_setting(e2e_client):
    url = f"/v1/visibility/schedule/{_make_schedule(e2e_client)}"
    assert e2e_client.put(url, json={"level": "friends"}).status_code == 200

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.put(url, json={"level": "public"}))

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert e2e_client.get(url).json()["level"] == "public"


def test_first_puts_keep_the_later_one(e2e_client):
    url = f"/v1/visibility/schedule/{_make_schedule(e2e_client)}"

    first, second = run_behind(
        lambda: e2e_client.put(url, json={"level": "friends"}),
        lambda: e2e_client.put(url, json={"level": "public"}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert e2e_client.get(url).json()["level"] == "public"


def test_patches_keep_both_additions(e2e_client):
    url = f"/v1/visibility/schedule/{_make_schedule(e2e_client)}"
    assert e2e_client.put(url, json={"level": "allowed_emails", "allowed_emails": ["a@x.com"]}).status_code == 200

    first, second = run_behind(
        lambda: e2e_client.patch(url, json={"add_emails": ["b@x.com"]}),
        lambda: e2e_client.patch(url, json={"add_emails": ["c@x.com"]}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert sorted(e2e_client.get(url).json()["allowed_emails"]) == ["a@x.com", "b@x.com", "c@x.com"]


@pytest.mark.parametrize("write", [
    pytest.param(lambda client, url: client.delete(url), id="delete"),
    pytest.param(lambda client, url: client.put(url, json={"level": "friends"}), id="put"),
    pytest.param(lambda client, url: client.patch(url, json={"level": "friends"}), id="patch"),
])
def test_write_waiting_behind_meeting_delete_is_not_found(e2e_client, write):
    meeting_id = _make_meeting(e2e_client)
    url = f"/v1/visibility/meeting/{meeting_id}"
    assert e2e_client.put(url, json={"level": "public"}).status_code == 200

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/meetings/{meeting_id}"),
        lambda: write(e2e_client, url),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "VisibilityNotFoundError"
    assert _visibility_rows(meeting_id) == []


def test_put_on_unset_meeting_waiting_behind_its_delete_leaves_no_setting(e2e_client):
    meeting_id = _make_meeting(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/meetings/{meeting_id}"),
        lambda: e2e_client.put(f"/v1/visibility/meeting/{meeting_id}", json={"level": "public"}),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert _visibility_rows(meeting_id) == []
