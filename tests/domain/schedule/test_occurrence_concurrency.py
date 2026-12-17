"""PostgreSQL에서 반복 일정의 회차를 쓰는 요청이 다른 요청과 겹칠 때
(PATCH·DELETE /v1/schedules/{parent_id}?instance_start=...)

회차 수정·삭제는 원본 일정 행을 잠그고 다시 읽는다. 같은 반복 일정의 회차 쓰기와 원본 삭제는 차례로 일어난다.

- 원본 삭제가 진행 중이면 회차 수정·삭제는 기다렸다가 404 ScheduleNotFoundError다
- 마지막 두 회차를 함께 지우면 나중 삭제가 앞 삭제를 보고 원본을 지운다
- 같은 회차를 두 번 고치면 예외 회차는 하나이고 나중 값이 남는다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.schedule import ScheduleException
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY

FIRST = "2030-01-01T10:00:00Z"
SECOND = "2030-01-02T10:00:00Z"


def _make_series(client) -> str:
    """2030-01-01, 2030-01-02 두 회차인 매일 반복 일정"""
    response = client.post("/v1/schedules", json={
        "title": "반복",
        "start_time": FIRST,
        "end_time": "2030-01-01T11:00:00Z",
        "recurrence_rule": "FREQ=DAILY",
        "recurrence_end": "2030-01-02T23:59:59Z",
    })
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _exceptions(parent_id: str) -> list[ScheduleException]:
    with Session(_session_manager.engine) as session:
        return list(session.exec(select(ScheduleException).where(ScheduleException.parent_id == parent_id)).all())


@pytest.mark.parametrize("write", [
    pytest.param(lambda client, parent_id: client.delete(
        f"/v1/schedules/{parent_id}", params={"instance_start": FIRST}), id="delete"),
    pytest.param(lambda client, parent_id: client.patch(
        f"/v1/schedules/{parent_id}", params={"instance_start": FIRST}, json={"title": "회차"}), id="update"),
])
def test_occurrence_write_waiting_behind_series_delete_is_not_found(e2e_client, write):
    parent_id = _make_series(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/schedules/{parent_id}"),
        lambda: write(e2e_client, parent_id),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "ScheduleNotFoundError"
    assert _exceptions(parent_id) == []


def test_deleting_the_last_two_occurrences_deletes_the_series(e2e_client):
    parent_id = _make_series(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/schedules/{parent_id}", params={"instance_start": FIRST}),
        lambda: e2e_client.delete(f"/v1/schedules/{parent_id}", params={"instance_start": SECOND}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert e2e_client.get(f"/v1/schedules/{parent_id}").status_code == 404


def test_second_update_of_an_occurrence_replaces_the_first(e2e_client):
    parent_id = _make_series(e2e_client)
    url = f"/v1/schedules/{parent_id}"

    first, second = run_behind(
        lambda: e2e_client.patch(url, params={"instance_start": FIRST}, json={"title": "처음"}),
        lambda: e2e_client.patch(url, params={"instance_start": FIRST}, json={"title": "나중"}),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert [exception.title for exception in _exceptions(parent_id)] == ["나중"]
