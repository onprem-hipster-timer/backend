"""게스트 생성·이름 찾기의 rate limit

- 게스트 이름 찾기·생성: 클라이언트 IP 단위 (app/ratelimit/config.py)
"""
import uuid

import pytest

from app.domain.guest.host import GuestHostStatus

CREATE = "/v1/guests"
LOOKUP = "/v1/guests/lookup"
TOKEN = {"X-Turnstile-Token": "t"}


@pytest.fixture
def resource(host):
    resource_id = uuid.uuid4()
    host.statuses[resource_id] = GuestHostStatus.OPEN
    return resource_id


@pytest.fixture
def rate_limited(guest_client, monkeypatch):
    import app.core.config as app_config
    from app.ratelimit.limiter import reset_limiter
    from app.ratelimit.storage.memory import reset_storage

    monkeypatch.setattr(app_config.settings, "RATE_LIMIT_ENABLED", True)
    reset_storage()
    reset_limiter()
    yield guest_client
    reset_storage()
    reset_limiter()


def _body(resource, name="민수", password="1234") -> dict:
    return {
        "resource_type": "meeting",
        "resource_id": str(resource),
        "name": name,
        "password": password,
    }


def _assert_limited_after(statuses, allowed):
    assert 429 not in statuses[:allowed], statuses
    assert statuses[allowed] == 429, statuses


def test_lookup_and_create_are_limited_per_ip_separately(rate_limited, resource):
    for _ in range(100):
        assert rate_limited.post(LOOKUP, json=_body(resource), headers=TOKEN).status_code == 200
    assert rate_limited.post(LOOKUP, json=_body(resource), headers=TOKEN).status_code == 429

    for i in range(100):
        assert rate_limited.post(CREATE, json=_body(resource, name=f"g{i}"), headers=TOKEN).status_code == 201
    assert rate_limited.post(CREATE, json=_body(resource, name="g100"), headers=TOKEN).status_code == 429


@pytest.mark.parametrize("path,limit", [(CREATE, 100), (LOOKUP, 100)])
def test_requests_with_different_tokens_from_one_ip_share_one_counter(rate_limited, tokens, resource, path, limit):
    statuses = []
    for i in range(limit + 1):
        headers = tokens.member(f"member-{i}")
        if path == CREATE:
            r = rate_limited.post(CREATE, json=_body(resource, name=f"g{i}"), headers={**headers, **TOKEN})
        else:
            r = rate_limited.post(LOOKUP, json=_body(resource), headers={**headers, **TOKEN})
        statuses.append(r.status_code)

    _assert_limited_after(statuses, limit)


def test_other_routes_still_count_per_token(rate_limited, tokens):
    """per_ip가 아닌 규칙은 토큰의 sub로 센다 (/v1/friends/requests: 분당 20회)"""
    first, second = tokens.member("member-a"), tokens.member("member-b")
    body = {"friend_code": "NOPE0000"}
    a = [rate_limited.post("/v1/friends/requests", json=body, headers=first).status_code for _ in range(20)]
    b = rate_limited.post("/v1/friends/requests", json=body, headers=second).status_code
    assert 429 not in a
    assert b != 429
    assert rate_limited.post("/v1/friends/requests", json=body, headers=first).status_code == 429
