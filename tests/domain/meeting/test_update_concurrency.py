"""PostgreSQL에서 미팅 수정과 회원의 다시 참여가 지우는 요청과 겹칠 때
(PATCH /v1/meetings/{id}, POST /v1/meetings/{id}/participate)

미팅 수정은 미팅 행을, 회원의 다시 참여(표시 이름 바꾸기)는 그 회원의 참여자 행을 잠그고 다시 읽는다.

- 미팅 삭제가 진행 중이면 수정은 기다렸다가 404 MeetingNotFoundError다
- 소유자가 그 회원의 참여자를 빼는 중이면 다시 참여는 기다렸다가 새 참여자로 201이다

도구는 tests/concurrency.py. 같은 미팅·참여자를 지우는 요청끼리는 tests/domain/meeting/test_write_concurrency.py
"""
from sqlmodel import Session, select

from app.db.session import _session_manager
from app.models.meeting import MeetingParticipant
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


def test_rejoin_waiting_behind_removal_joins_again(multi_user_e2e):
    owner = multi_user_e2e.as_user("owner")
    member = multi_user_e2e.as_user("member")
    meeting_id = _make_meeting(owner)
    assert owner.put(f"/v1/visibility/meeting/{meeting_id}", json={"level": "public"}).status_code == 200
    joined = member.post(f"/v1/meetings/{meeting_id}/participate", json={"display_name": "처음"})
    assert joined.status_code == 201, joined.text
    participant_id = joined.json()["id"]

    first, second = run_behind(
        lambda: owner.delete(f"/v1/meetings/{meeting_id}/participants/{participant_id}"),
        lambda: member.post(f"/v1/meetings/{meeting_id}/participate", json={"display_name": "다시"}),
    )

    assert first.status_code == 200
    assert second.status_code == 201, second.text
    assert second.json()["id"] != participant_id
    with Session(_session_manager.engine) as session:
        names = session.exec(
            select(MeetingParticipant.display_name).where(MeetingParticipant.meeting_id == meeting_id)
        ).all()
    assert names == ["다시"]
