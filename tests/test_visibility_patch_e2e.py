"""
PATCH /v1/visibility/{resource_type}/{resource_id} E2E 테스트

- 준 필드만 바꾼다. level이 없으면 레벨은 그대로이고, 설정이 없는 항목은 private이다
- 레벨이 그대로면 허용 목록은 지금 목록 + add - remove다. 있는 항목 더하기와 없는 항목 빼기는 바꾸는 것이 없다
- 레벨이 바뀌면 이전 레벨의 목록은 지워지고 add는 빈 목록에서 시작한다
- 바뀐 레벨이 쓰지 않는 목록을 바꾸려 하면 422 VisibilityListNotForLevelError이고 아무것도 저장하지 않는다
- 같은 항목을 add_*와 remove_*에 함께 주면 레벨과 상관없이 422이고 아무것도 저장하지 않는다
- 빈 본문은 422, 친구가 아닌 회원을 더하면 400, 다른 회원의 것·없는 것·종류가 다른 것은 같은 404다
- PUT은 그대로 목록 전체를 바꾼다
"""
from uuid import uuid4

import pytest


def _make_schedule(client) -> str:
    return client.post(
        "/v1/schedules",
        json={"title": "테스트 일정", "start_time": "2024-01-01T10:00:00Z", "end_time": "2024-01-01T12:00:00Z"},
    ).json()["id"]


def _befriend(client_a, client_b) -> None:
    code = client_b.get("/v1/users/me").json()["friend_code"]
    assert client_a.post("/v1/friends/requests", json={"friend_code": code}).status_code == 201
    request_id = client_b.get("/v1/friends/requests/received").json()[0]["id"]
    assert client_b.post(f"/v1/friends/requests/{request_id}/accept").status_code == 200


def _lists(response) -> tuple:
    body = response.json()
    return body["level"], body["allowed_user_ids"], body["allowed_emails"], body["allowed_domains"]


def _stored(client, schedule_id: str) -> tuple:
    r = client.get(f"/v1/visibility/schedule/{schedule_id}")
    return r.status_code, _lists(r) if r.status_code == 200 else None


@pytest.fixture
def owner(multi_user_e2e):
    """user-a. friend-b·friend-c와 친구이고 stranger와는 친구가 아니다"""
    client_a = multi_user_e2e.as_user("user-a")
    for friend in ("friend-b", "friend-c"):
        _befriend(client_a, multi_user_e2e.as_user(friend))
    multi_user_e2e.as_user("stranger").get("/v1/users/me")
    return client_a


@pytest.fixture
def schedule_id(owner) -> str:
    return _make_schedule(owner)


# ============ 목록 더하기·빼기 ============

@pytest.mark.e2e
def test_이메일과_도메인을_허용한_뒤_이메일을_더하면_기존_이메일과_도메인이_남는다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_emails": ["a@example.com"], "allowed_domains": ["corp.com"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"add_emails": ["B@Example.com "]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("allowed_emails", [], ["a@example.com", "b@example.com"], ["corp.com"])
    assert _stored(owner, schedule_id) == (200, _lists(r))


@pytest.mark.e2e
def test_선택한_친구에_친구를_더하면_기존_친구가_남는다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "selected", "allowed_user_ids": ["friend-b"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"add_user_ids": ["friend-c"]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("selected", ["friend-b", "friend-c"], [], [])


@pytest.mark.e2e
def test_목록에서_빼면_그_항목만_없어진다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}", json={
        "level": "allowed_emails", "allowed_emails": ["a@example.com", "b@example.com"],
        "allowed_domains": ["corp.com", "org.com"],
    })

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"remove_emails": ["A@example.com"], "remove_domains": ["org.com"]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("allowed_emails", [], ["b@example.com"], ["corp.com"])


@pytest.mark.e2e
def test_있는_항목을_더하거나_없는_항목을_빼면_목록이_그대로다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "selected", "allowed_user_ids": ["friend-b"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"add_user_ids": ["friend-b"], "remove_user_ids": ["friend-c"]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("selected", ["friend-b"], [], [])


@pytest.mark.e2e
@pytest.mark.parametrize(
    ("before", "body", "message"),
    [
        ({"level": "selected", "allowed_user_ids": ["friend-b"]},
         {"add_user_ids": ["friend-b", "friend-c"], "remove_user_ids": ["friend-c"]},
         "add_user_ids and remove_user_ids both contain friend-c"),
        ({"level": "allowed_emails", "allowed_emails": ["a@example.com"]},
         {"add_emails": ["B@Example.com"], "remove_emails": [" b@example.COM "]},
         "add_emails and remove_emails both contain b@example.com"),
        ({"level": "allowed_emails", "allowed_domains": ["corp.com"]},
         {"add_domains": ["org.com"], "remove_domains": ["corp.com", "ORG.com"]},
         "add_domains and remove_domains both contain org.com"),
        ({"level": "friends"},
         {"add_emails": ["a@example.com"], "remove_emails": ["a@example.com"]},
         "add_emails and remove_emails both contain a@example.com"),
    ],
    ids=["친구", "대소문자·공백이_다른_이메일", "도메인", "그_목록을_쓰지_않는_레벨"],
)
def test_같은_항목을_더하면서_빼면_422이고_목록이_그대로다(owner, schedule_id, before, body, message):
    owner.put(f"/v1/visibility/schedule/{schedule_id}", json=before)
    stored = _stored(owner, schedule_id)

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json=body)

    assert r.status_code == 422, r.text
    assert message in r.text
    assert _stored(owner, schedule_id) == stored


@pytest.mark.e2e
def test_설정이_없는_항목에_같은_항목을_더하면서_빼면_422이고_설정이_생기지_않는다(owner, schedule_id):
    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={
        "level": "allowed_emails", "add_domains": ["corp.com"], "remove_domains": ["corp.com"],
    })

    assert r.status_code == 422, r.text
    assert _stored(owner, schedule_id) == (404, None)


@pytest.mark.e2e
def test_같은_변경을_두_번_보내도_결과가_같다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "selected", "allowed_user_ids": ["friend-b"]})
    body = {"add_user_ids": ["friend-c"], "remove_user_ids": ["friend-b"]}

    first = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json=body)
    second = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json=body)

    assert _lists(first) == _lists(second) == ("selected", ["friend-c"], [], [])


@pytest.mark.e2e
def test_같은_레벨을_함께_주면_목록을_합친다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_domains": ["corp.com"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"level": "allowed_emails", "add_emails": ["a@example.com"]})

    assert _lists(r) == ("allowed_emails", [], ["a@example.com"], ["corp.com"])


# ============ 레벨 바꾸기 ============

@pytest.mark.e2e
def test_레벨만_주면_목록_없이_레벨이_바뀐다(owner, schedule_id):
    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"level": "public"})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("public", [], [], [])


@pytest.mark.e2e
def test_다른_레벨로_바꾸면_이전_레벨의_목록이_지워진다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_emails": ["a@example.com"], "allowed_domains": ["corp.com"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"level": "selected", "add_user_ids": ["friend-b"]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("selected", ["friend-b"], [], [])


@pytest.mark.e2e
def test_다른_레벨을_거쳐_돌아오면_예전_목록은_없고_새로_더한_것만_있다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_emails": ["a@example.com"]})
    owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"level": "friends"})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"level": "allowed_emails", "add_domains": ["corp.com"]})

    assert _lists(r) == ("allowed_emails", [], [], ["corp.com"])


@pytest.mark.e2e
def test_설정이_없는_항목에_레벨과_목록을_주면_빈_목록에서_시작한다(owner, schedule_id):
    assert _stored(owner, schedule_id) == (404, None)

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}",
                    json={"level": "allowed_emails", "add_emails": ["a@example.com"], "remove_domains": ["x.com"]})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("allowed_emails", [], ["a@example.com"], [])


# ============ 레벨이 쓰지 않는 목록 ============

@pytest.mark.e2e
@pytest.mark.parametrize(
    ("before", "body", "fields"),
    [
        ({"level": "friends"}, {"add_emails": ["a@example.com"]}, "add_emails"),
        ({"level": "selected", "allowed_user_ids": ["friend-b"]}, {"add_domains": ["corp.com"]}, "add_domains"),
        ({"level": "allowed_emails", "allowed_emails": ["a@example.com"]}, {"add_user_ids": ["friend-b"]},
         "add_user_ids"),
        ({"level": "selected", "allowed_user_ids": ["friend-b"]},
         {"level": "public", "remove_user_ids": ["friend-b"]}, "remove_user_ids"),
        (None, {"add_user_ids": ["friend-b"], "remove_emails": ["a@example.com"]}, "add_user_ids, remove_emails"),
    ],
    ids=["친구_공개에_이메일", "선택한_친구에_도메인", "허용_이메일에_친구", "공개로_바꾸며_친구_빼기", "설정_없는_항목에_목록"],
)
def test_바뀐_레벨이_쓰지_않는_목록을_주면_422이고_아무것도_바뀌지_않는다(owner, schedule_id, before, body, fields):
    if before:
        owner.put(f"/v1/visibility/schedule/{schedule_id}", json=before)
    stored = _stored(owner, schedule_id)

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json=body)

    assert r.status_code == 422, r.text
    assert r.json()["error_type"] == "VisibilityListNotForLevelError"
    assert r.json()["message"].startswith(f"{fields} cannot be used with visibility level ")
    assert _stored(owner, schedule_id) == stored


@pytest.mark.e2e
def test_레벨이_쓰지_않는_목록이라도_빈_목록이면_바꾸는_것이_없다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}", json={"level": "friends"})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"add_emails": []})

    assert r.status_code == 200, r.text
    assert _lists(r) == ("friends", [], [], [])


# ============ 본문 검증 ============

@pytest.mark.e2e
@pytest.mark.parametrize("body", [{}, {"level": None}, {"add_emails": None}], ids=["빈_본문", "레벨_null", "목록_null"])
def test_바꿀_필드가_없으면_422이고_설정이_생기지_않는다(owner, schedule_id, body):
    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json=body)

    assert r.status_code == 422
    assert _stored(owner, schedule_id) == (404, None)


@pytest.mark.e2e
def test_친구가_아닌_회원을_더하면_400이고_목록이_그대로다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "selected", "allowed_user_ids": ["friend-b"]})

    r = owner.patch(f"/v1/visibility/schedule/{schedule_id}", json={"add_user_ids": ["friend-c", "stranger"]})

    assert r.status_code == 400
    assert r.json()["error_type"] == "CannotShareWithNonFriendError"
    assert _stored(owner, schedule_id) == (200, ("selected", ["friend-b"], [], []))


# ============ 주인 ============

@pytest.mark.e2e
def test_다른_회원의_것이나_없는_것이나_종류가_다른_것은_같은_404이고_바뀌지_않는다(multi_user_e2e, owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_emails": ["a@example.com"]})
    stored = _stored(owner, schedule_id)
    other = multi_user_e2e.as_user("friend-b")
    body = {"add_emails": ["b@example.com"]}

    responses = [
        other.patch(f"/v1/visibility/schedule/{schedule_id}", json=body),
        owner.patch(f"/v1/visibility/schedule/{uuid4()}", json=body),
        owner.patch(f"/v1/visibility/todo/{schedule_id}", json=body),
    ]

    assert [r.status_code for r in responses] == [404] * 3
    assert {(r.json()["error_type"], r.json()["message"]) for r in responses} == {
        ("VisibilityNotFoundError", "Visibility setting not found"),
    }
    assert _stored(owner, schedule_id) == stored


@pytest.mark.e2e
def test_PUT은_그대로_목록_전체를_바꾼다(owner, schedule_id):
    owner.put(f"/v1/visibility/schedule/{schedule_id}",
              json={"level": "allowed_emails", "allowed_emails": ["a@example.com"], "allowed_domains": ["corp.com"]})

    r = owner.put(f"/v1/visibility/schedule/{schedule_id}",
                  json={"level": "allowed_emails", "allowed_emails": ["b@example.com"]})

    assert _lists(r) == ("allowed_emails", [], ["b@example.com"], [])
