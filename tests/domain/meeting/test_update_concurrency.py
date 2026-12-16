"""PostgreSQL에서 미팅 수정이 미팅 삭제와 겹칠 때 (PATCH /v1/meetings/{id})

미팅 수정은 미팅 행을 잠그고 다시 읽는다.

- 미팅 삭제가 진행 중이면 수정은 기다렸다가 404 MeetingNotFoundError다

도구는 tests/concurrency.py. 같은 미팅·참여자를 지우는 요청끼리는 tests/domain/meeting/test_write_concurrency.py
"""
from tests.concurrency import POSTGRES_ONLY, run_behind

pytestmark = POSTGRES_ONLY

MEETING = {
    "title": "미팅",
    "start_date": "2024-02-05",
    "end_date": "2024-02-09",
    "timezone": "UTC",
    "mode": "hourly",
    "start_time": "09:00:00",
    "end_time": "18:00:00",
}


def _make_meeting(client) -> str:
    response = client.post("/v1/meetings", json=MEETING)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def test_update_waiting_behind_delete_is_not_found(e2e_client):
    meeting_id = _make_meeting(e2e_client)

    first, second = run_behind(
        lambda: e2e_client.delete(f"/v1/meetings/{meeting_id}"),
        lambda: e2e_client.patch(f"/v1/meetings/{meeting_id}", json={"title": "바꾼 제목"}),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "MeetingNotFoundError"
