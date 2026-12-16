"""PostgreSQL에서 할 일 쪽 흐름이 투영 일정을 지울 때 그 일정의 공개 범위 쓰기와 겹치면

할 일의 마감 제거·삭제가 linked_schedule_policy=delete로 투영 일정을 지울 때는 일정 행을 잠근 뒤 공개 범위와 일정을 지운다.
공개 범위 쓰기(PUT·DELETE /v1/visibility/schedule/{id})도 일정 행을 잠그므로 둘은 차례로 일어난다.

- 공개 범위 쓰기가 진행 중이면 마감 제거는 기다렸다가 그 설정까지 지우고 200이다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.schedule import Schedule
from app.models.visibility import ResourceVisibility
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


@pytest.mark.parametrize("write, existing", [
    pytest.param(lambda client, url: client.put(url, json={"level": "friends"}), False, id="first-put"),
    pytest.param(lambda client, url: client.delete(url), True, id="delete"),
])
def test_deadline_removal_waiting_behind_visibility_write_removes_the_setting(e2e_client, write, existing):
    response = e2e_client.post("/v1/todos", json={"title": "할 일", "deadline": "2030-01-01T10:00:00Z"})
    assert response.status_code == 201, response.text
    todo_id = response.json()["id"]
    with Session(_session_manager.engine) as session:
        schedule_id = session.exec(select(Schedule.id).where(Schedule.source_todo_id == todo_id)).one()
    url = f"/v1/visibility/schedule/{schedule_id}"
    if existing:
        assert e2e_client.put(url, json={"level": "public"}).status_code == 200

    first, second = run_behind(
        lambda: write(e2e_client, url),
        lambda: e2e_client.patch(f"/v1/todos/{todo_id}", json={"deadline": None, "linked_schedule_policy": "delete"}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    with Session(_session_manager.engine) as session:
        assert session.get(Schedule, schedule_id) is None
        assert session.exec(
            select(ResourceVisibility).where(ResourceVisibility.resource_id == schedule_id)
        ).all() == []
