"""
할 일 목록의 상태·마감 필터 (GET /v1/todos의 status, deadline_start, deadline_end)

- status는 그 상태 중 하나인 할 일, 모르는 값은 422
- 마감 구간은 [deadline_start, deadline_end). 시간대가 없는 값은 UTC
- 경계를 하나라도 주면 마감이 없는 할 일은 빠진다
- 내 할 일은 태그 필터와 함께 판정하고, 맞는 할 일의 조상은 include_reason ANCESTOR로 함께 온다
- 공유받은 할 일에도 같은 필터를 쓴다
"""
import pytest


def _todo(client, title, **fields) -> dict:
    r = client.post("/v1/todos", json={"title": title, **fields})
    assert r.status_code == 201, r.text
    return r.json()


def _titles(client, **params) -> list[str]:
    r = client.get("/v1/todos", params=params)
    assert r.status_code == 200, r.text
    return [todo["title"] for todo in r.json()]


@pytest.mark.e2e
def test_할_일이_없으면_필터를_줘도_빈_목록이다(e2e_client):
    assert _titles(e2e_client, status="DONE", deadline_start="2024-01-01T00:00:00Z") == []


@pytest.mark.e2e
def test_상태를_주면_그_상태의_할_일만_온다(e2e_client):
    done = _todo(e2e_client, "끝낸 일")
    e2e_client.patch(f"/v1/todos/{done['id']}", json={"status": "DONE"})
    cancelled = _todo(e2e_client, "취소한 일")
    e2e_client.patch(f"/v1/todos/{cancelled['id']}", json={"status": "CANCELLED"})
    _todo(e2e_client, "남은 일")

    assert _titles(e2e_client, status="DONE") == ["끝낸 일"]
    assert sorted(_titles(e2e_client, status=["DONE", "CANCELLED"])) == ["끝낸 일", "취소한 일"]


@pytest.mark.e2e
def test_모르는_상태를_주면_422다(e2e_client):
    _todo(e2e_client, "할 일")
    r = e2e_client.get("/v1/todos", params={"status": "FINISHED"})
    assert r.status_code == 422
    assert e2e_client.get("/v1/todos", params={"status": "done"}).status_code == 422


@pytest.mark.e2e
def test_마감_구간은_시작을_넣고_끝을_뺀다(e2e_client):
    _todo(e2e_client, "시작 직전", deadline="2024-01-07T23:59:59Z")
    _todo(e2e_client, "시작 시각", deadline="2024-01-08T00:00:00Z")
    _todo(e2e_client, "끝 직전", deadline="2024-01-14T23:59:59Z")
    _todo(e2e_client, "끝 시각", deadline="2024-01-15T00:00:00Z")

    week = {"deadline_start": "2024-01-08T00:00:00Z", "deadline_end": "2024-01-15T00:00:00Z"}
    assert _titles(e2e_client, **week) == ["시작 시각", "끝 직전"]


@pytest.mark.e2e
def test_마감_경계를_하나만_주면_그쪽만_자른다(e2e_client):
    _todo(e2e_client, "이른 마감", deadline="2024-01-01T00:00:00Z")
    _todo(e2e_client, "늦은 마감", deadline="2024-02-01T00:00:00Z")

    assert _titles(e2e_client, deadline_start="2024-01-15T00:00:00Z") == ["늦은 마감"]
    assert _titles(e2e_client, deadline_end="2024-01-15T00:00:00Z") == ["이른 마감"]


@pytest.mark.e2e
def test_마감_경계를_주면_마감이_없는_할_일은_빠진다(e2e_client):
    _todo(e2e_client, "마감 없음")
    _todo(e2e_client, "마감 있음", deadline="2024-01-10T00:00:00Z")

    assert _titles(e2e_client, deadline_start="2000-01-01T00:00:00Z") == ["마감 있음"]
    assert _titles(e2e_client, deadline_end="2100-01-01T00:00:00Z") == ["마감 있음"]
    assert sorted(_titles(e2e_client)) == ["마감 없음", "마감 있음"]


@pytest.mark.e2e
def test_시작과_끝이_같으면_빈_구간이다(e2e_client):
    _todo(e2e_client, "그 시각", deadline="2024-01-10T00:00:00Z")
    at = "2024-01-10T00:00:00Z"
    assert _titles(e2e_client, deadline_start=at, deadline_end=at) == []


@pytest.mark.e2e
def test_경계의_시간대는_UTC로_바꿔_비교하고_시간대가_없으면_UTC다(e2e_client):
    _todo(e2e_client, "UTC 03시", deadline="2024-01-10T03:00:00Z")

    # 2024-01-10T12:00+09:00은 UTC 03:00
    assert _titles(e2e_client, deadline_start="2024-01-10T12:00:00+09:00") == ["UTC 03시"]
    assert _titles(e2e_client, deadline_end="2024-01-10T12:00:00+09:00") == []
    assert _titles(e2e_client, deadline_start="2024-01-10T03:00:00") == ["UTC 03시"]
    assert _titles(e2e_client, deadline_start="2024-01-10T03:00:01") == []


@pytest.mark.e2e
def test_상태와_마감을_함께_주면_둘_다_맞는_할_일만_온다(e2e_client):
    done = _todo(e2e_client, "끝낸 이번 주 일", deadline="2024-01-10T00:00:00Z")
    e2e_client.patch(f"/v1/todos/{done['id']}", json={"status": "DONE"})
    _todo(e2e_client, "남은 이번 주 일", deadline="2024-01-10T00:00:00Z")
    late = _todo(e2e_client, "끝낸 다음 주 일", deadline="2024-01-17T00:00:00Z")
    e2e_client.patch(f"/v1/todos/{late['id']}", json={"status": "DONE"})

    week = {"deadline_start": "2024-01-08T00:00:00Z", "deadline_end": "2024-01-15T00:00:00Z"}
    assert _titles(e2e_client, status="DONE", **week) == ["끝낸 이번 주 일"]


@pytest.mark.e2e
def test_맞는_하위_할_일의_부모는_맞지_않아도_ANCESTOR로_온다(e2e_client):
    parent = _todo(e2e_client, "부모")
    child = _todo(e2e_client, "하위", parent_id=parent["id"], deadline="2024-01-10T00:00:00Z")
    _todo(e2e_client, "다른 일")

    r = e2e_client.get("/v1/todos", params={"deadline_start": "2024-01-08T00:00:00Z"})
    reasons = {todo["id"]: todo["include_reason"] for todo in r.json()}
    assert reasons == {child["id"]: "MATCH", parent["id"]: "ANCESTOR"}


@pytest.mark.e2e
def test_부모와_하위가_모두_맞으면_둘_다_MATCH다(e2e_client):
    parent = _todo(e2e_client, "부모")
    child = _todo(e2e_client, "하위", parent_id=parent["id"])

    r = e2e_client.get("/v1/todos", params={"status": "UNSCHEDULED"})
    reasons = {todo["id"]: todo["include_reason"] for todo in r.json()}
    assert reasons == {child["id"]: "MATCH", parent["id"]: "MATCH"}


@pytest.mark.e2e
def test_태그와_상태를_함께_주면_둘_다_맞는_할_일만_MATCH다(e2e_client):
    group = e2e_client.post("/v1/tags/groups", json={"name": "운동", "color": "#FF5733"}).json()
    tag = e2e_client.post("/v1/tags", json={"name": "달리기", "color": "#00FF00", "group_id": group["id"]}).json()
    done = _todo(e2e_client, "태그 있고 끝냄", tag_ids=[tag["id"]])
    e2e_client.patch(f"/v1/todos/{done['id']}", json={"status": "DONE"})
    _todo(e2e_client, "태그 있고 남음", tag_ids=[tag["id"]])
    other = _todo(e2e_client, "태그 없고 끝냄")
    e2e_client.patch(f"/v1/todos/{other['id']}", json={"status": "DONE"})

    assert _titles(e2e_client, tag_ids=[tag["id"]], status="DONE") == ["태그 있고 끝냄"]


@pytest.mark.e2e
def test_공유받은_할_일에도_상태와_마감_필터를_쓴다(multi_user_e2e):
    owner = multi_user_e2e.as_user("owner")
    viewer = multi_user_e2e.as_user("viewer")
    inside = _todo(owner, "공유 이번 주", deadline="2024-01-10T00:00:00Z")
    outside = _todo(owner, "공유 다음 주", deadline="2024-01-17T00:00:00Z")
    no_deadline = _todo(owner, "공유 마감 없음")
    for todo in (inside, outside, no_deadline):
        assert owner.put(f"/v1/visibility/todo/{todo['id']}", json={"level": "public"}).status_code == 200
    owner.patch(f"/v1/todos/{inside['id']}", json={"status": "DONE"})
    _todo(viewer, "내 이번 주", deadline="2024-01-11T00:00:00Z")

    week = {"deadline_start": "2024-01-08T00:00:00Z", "deadline_end": "2024-01-15T00:00:00Z"}
    assert _titles(viewer, scope="shared", **week) == ["공유 이번 주"]
    assert sorted(_titles(viewer, scope="all", **week)) == ["공유 이번 주", "내 이번 주"]
    assert _titles(viewer, scope="shared", status="UNSCHEDULED") == ["공유 마감 없음"]
