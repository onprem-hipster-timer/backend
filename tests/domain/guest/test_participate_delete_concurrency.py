"""PostgreSQL에서 참여 등록이 미팅 삭제나 게스트 폐기와 겹칠 때 (POST /v1/meetings/{meeting_id}/participate)

참여 등록은 미팅 행을, 게스트는 자기 게스트 행도 잠그고(FOR KEY SHARE) 다시 확인한다.

- 미팅 삭제가 진행 중이면 회원과 게스트 모두 기다렸다가 404 MeetingNotFoundError다. 미팅 수정·공개 범위 쓰기는 이 잠금을
  기다리지 않는다
- 그 게스트의 폐기(DELETE /v1/guests/me)가 진행 중이면 게스트의 참여 등록은 기다렸다가 폐기된 게스트처럼 403
  GuestAccessDeniedError다

도구는 tests/concurrency.py
"""
import uuid

import pytest

from tests.concurrency import POSTGRES_ONLY, run_behind
from tests.domain.guest.helpers import make_guest
from tests.domain.guest.meeting_helpers import MEMBER, OWNER, create_meeting

pytestmark = POSTGRES_ONLY


@pytest.fixture
def client(guest_client, meeting_host):
    return guest_client


@pytest.fixture
def meeting_id(client, tokens) -> str:
    return create_meeting(client, tokens)


@pytest.mark.parametrize("participant", ["member", "guest"])
def test_participation_waiting_behind_meeting_delete_is_not_found(client, tokens, kratos, meeting_id, participant):
    if participant == "member":
        headers = tokens.member(MEMBER)
    else:
        headers = tokens.guest(make_guest(kratos, uuid.UUID(meeting_id), "민수").identity_id)

    first, second = run_behind(
        lambda: client.delete(f"/v1/meetings/{meeting_id}", headers=tokens.member(OWNER)),
        lambda: client.post(f"/v1/meetings/{meeting_id}/participate", json={"display_name": "참여"}, headers=headers),
    )

    assert first.status_code == 200
    assert second.status_code == 404, second.text
    assert second.json()["error_type"] == "MeetingNotFoundError"


def test_guest_participation_waiting_behind_its_discard_is_denied(client, tokens, kratos, meeting_id):
    headers = tokens.guest(make_guest(kratos, uuid.UUID(meeting_id), "민수").identity_id)

    first, second = run_behind(
        lambda: client.delete("/v1/guests/me", headers={**headers, "X-Turnstile-Token": "t"}),
        lambda: client.post(f"/v1/meetings/{meeting_id}/participate", json={"display_name": "참여"}, headers=headers),
    )

    assert first.status_code == 204
    assert second.status_code == 403, second.text
    assert second.json()["error_type"] == "GuestAccessDeniedError"
