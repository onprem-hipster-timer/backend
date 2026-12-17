"""PostgreSQL에서 같은 타이머를 쓰는 요청이 겹칠 때 (PATCH /v1/timers/{id}, pause·resume, DELETE)

타이머를 쓰는 요청은 연결 Todo 행 → 타이머 행 순서로 잠그고 다시 읽는다(stop·cancel과 같다). Todo·일정 삭제가 연결 타이머를
지우거나 연결을 끊을 때도 타이머 행을 잠그고 다시 읽어, 그동안 지워진 타이머는 건너뛴다.

- 같은 타이머를 두 번 지우면 나중 것은 기다렸다가 404 TimerNotFoundError다
- 삭제가 진행 중이면 pause·resume·수정은 기다렸다가 404 TimerNotFoundError다
- stop이 진행 중이면 pause는 기다렸다가 400 InvalidTimerStatusError이고 타이머는 COMPLETED로 남는다
- Todo·일정 삭제가 연결 타이머를 지우는 중이면 타이머 삭제는 기다렸다가 404다
- 타이머 삭제가 진행 중이면 그 타이머를 지우려던 Todo·일정 삭제는 기다렸다가 남은 것만 처리하고 200이다

도구는 tests/concurrency.py
"""
import pytest
from sqlmodel import Session

from app.core.constants import TimerStatus
from app.db.session import _session_manager
from app.models.timer import TimerSession
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY


def _post(client, path: str, body: dict) -> str:
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _make_timer(client, **links) -> str:
    return _post(client, "/v1/timers", {"title": "타이머", "allocated_duration": 1800, **links})


def _make_schedule(client) -> str:
    return _post(client, "/v1/schedules", {
        "title": "일정", "start_time": "2030-01-01T10:00:00Z", "end_time": "2030-01-01T11:00:00Z",
    })


def _timer(timer_id: str) -> TimerSession | None:
    with Session(_session_manager.engine) as session:
        return session.get(TimerSession, timer_id)


def test_second_delete_waits_and_is_not_found(e2e_client):
    url = f"/v1/timers/{_make_timer(e2e_client)}"

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: e2e_client.delete(url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TimerNotFoundError"


@pytest.mark.parametrize("command, paused", [
    pytest.param(lambda client, url: client.patch(f"{url}/pause"), False, id="pause"),
    pytest.param(lambda client, url: client.patch(f"{url}/resume"), True, id="resume"),
    pytest.param(lambda client, url: client.patch(url, json={"title": "바꾼 제목"}), False, id="update"),
])
def test_write_waiting_behind_delete_is_not_found(e2e_client, command, paused):
    url = f"/v1/timers/{_make_timer(e2e_client)}"
    if paused:
        assert e2e_client.patch(f"{url}/pause").status_code == 200

    first, second = run_behind(lambda: e2e_client.delete(url), lambda: command(e2e_client, url))

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "TimerNotFoundError"


def test_pause_waiting_behind_stop_is_rejected(e2e_client):
    timer_id = _make_timer(e2e_client)
    url = f"/v1/timers/{timer_id}"

    first, second = run_behind(lambda: e2e_client.post(f"{url}/stop"), lambda: e2e_client.patch(f"{url}/pause"))

    assert first.status_code == 200
    assert second.status_code == 400, second.text
    assert second.json()["error_type"] == "InvalidTimerStatusError"
    assert _timer(timer_id).status == TimerStatus.COMPLETED.value


def test_delete_waiting_behind_todo_delete_is_not_found(e2e_client):
    todo_id = _post(e2e_client, "/v1/todos", {"title": "할 일"})
    timer_id = _make_timer(e2e_client, todo_id=todo_id)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/todos/{todo_id}?linked_timer_policy=delete"),
        lambda: e2e_client.delete(f"/v1/timers/{timer_id}"),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert _timer(timer_id) is None


@pytest.mark.parametrize("owner_delete", [
    pytest.param(lambda client, todo_id, schedule_id: client.delete(
        f"/v1/todos/{todo_id}?linked_timer_policy=delete"), id="todo"),
    pytest.param(lambda client, todo_id, schedule_id: client.delete(
        f"/v1/schedules/{schedule_id}?linked_timer_policy=delete"), id="schedule"),
])
def test_owner_delete_waiting_behind_timer_delete_skips_it(e2e_client, owner_delete):
    todo_id = _post(e2e_client, "/v1/todos", {"title": "할 일"})
    schedule_id = _make_schedule(e2e_client)
    timer_id = _make_timer(e2e_client, todo_id=todo_id, schedule_id=schedule_id)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/timers/{timer_id}"),
        lambda: owner_delete(e2e_client, todo_id, schedule_id),
    )

    assert first.status_code == 200
    assert second.status_code == 200, second.text
    assert _timer(timer_id) is None
