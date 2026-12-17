"""PostgreSQL에서 게스트 이름 바꾸기(Kratos 설정 훅)가 그 게스트의 폐기와 겹칠 때
(POST /internal/kratos/hooks/settings/profile, DELETE /v1/guests/me)

이름 바꾸기는 게스트 행을 잠그고 다시 읽는다. 폐기가 진행 중이면 기다렸다가 없는 게스트처럼 거절(403)한다.

도구는 tests/concurrency.py
"""
import uuid

import pytest

from tests.concurrency import POSTGRES_ONLY, run_behind
from tests.domain.guest.helpers import make_guest
from tests.domain.guest.meeting_helpers import create_meeting

pytestmark = POSTGRES_ONLY

SETTINGS = "/internal/kratos/hooks/settings/profile"


@pytest.fixture
def client(guest_client, meeting_host):
    return guest_client


def test_rename_waiting_behind_discard_is_refused(client, tokens, kratos):
    guest = make_guest(kratos, uuid.UUID(create_meeting(client, tokens)), "민수")
    traits = {**kratos.identities[guest.identity_id]["traits"], "name": "철수"}

    first, second = run_behind(
        lambda: client.delete("/v1/guests/me", headers={**tokens.guest(guest.identity_id), "X-Turnstile-Token": "t"}),
        lambda: client.post(
            SETTINGS,
            json={"identity_id": guest.identity_id, "schema_id": "guest", "traits": traits},
            headers=tokens.hook(),
        ),
    )

    assert first.status_code == 204
    assert second.status_code == 403, second.text
