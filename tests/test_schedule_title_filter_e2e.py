"""
일정 목록의 title(제목 정규식) E2E 테스트

정규식은 DB가 검사한다. SQLite에서는 Python re, PostgreSQL에서는 PostgreSQL 정규식이다.
"""
import os
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.crud import schedule as schedule_crud

RANGE = {"start_date": "2024-01-01T00:00:00Z", "end_date": "2024-01-31T23:59:59Z"}
POSTGRESQL = (os.environ.get("TEST_DATABASE_URL") or "").startswith("postgresql")

WEEKLY_MONDAY = {
    "title": "주간 회의",
    "start_time": "2024-01-01T10:00:00Z",  # 월요일
    "end_time": "2024-01-01T11:00:00Z",
    "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO",
    "recurrence_end": "2024-01-29T23:59:59Z",  # 1, 8, 15, 22, 29일
}


def _create(client, title: str, day: int = 3, **extra) -> str:
    body = {
        "title": title,
        "start_time": f"2024-01-{day:02d}T10:00:00Z",
        "end_time": f"2024-01-{day:02d}T11:00:00Z",
        **extra,
    }
    response = client.post("/v1/schedules", json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _titles(client, title: str, **params) -> list[str]:
    response = client.get("/v1/schedules", params={**RANGE, **params, "title": title})
    assert response.status_code == 200, response.text
    return [item["title"] for item in response.json()]


def _rename_occurrence(client, parent_id: str, instance_start: str, title: str) -> None:
    response = client.patch(
        f"/v1/schedules/{parent_id}", params={"instance_start": instance_start}, json={"title": title},
    )
    assert response.status_code == 200, response.text


@pytest.mark.e2e
def test_제목의_어디든_정규식에_맞는_일정만_나온다(e2e_client):
    _create(e2e_client, "치과 예약", day=3)
    _create(e2e_client, "보고서 제출", day=4)
    _create(e2e_client, "주간 보고", day=5)

    assert sorted(_titles(e2e_client, "보고")) == ["보고서 제출", "주간 보고"]
    assert _titles(e2e_client, "^보고") == ["보고서 제출"]
    assert sorted(_titles(e2e_client, "치과|제출$")) == ["보고서 제출", "치과 예약"]
    assert _titles(e2e_client, "없는 제목") == []


@pytest.mark.e2e
def test_대소문자는_구분하고_앞에_i_옵션을_붙이면_무시한다(e2e_client):
    _create(e2e_client, "Weekly Sync")

    assert _titles(e2e_client, "weekly") == []
    assert _titles(e2e_client, "(?i)weekly") == ["Weekly Sync"]


@pytest.mark.e2e
def test_기간_밖의_일정은_제목이_맞아도_나오지_않는다(e2e_client):
    _create(e2e_client, "치과", day=3)
    response = e2e_client.post("/v1/schedules", json={
        "title": "치과", "start_time": "2024-03-01T10:00:00Z", "end_time": "2024-03-01T11:00:00Z",
    })
    assert response.status_code == 201

    assert _titles(e2e_client, "치과") == ["치과"]


@pytest.mark.e2e
def test_반복_일정은_제목이_맞으면_기간_안의_회차가_모두_나온다(e2e_client):
    _create(e2e_client, WEEKLY_MONDAY["title"], **{k: v for k, v in WEEKLY_MONDAY.items() if k != "title"})

    assert _titles(e2e_client, "회의") == ["주간 회의"] * 5


@pytest.mark.e2e
def test_제목을_바꾼_회차는_바꾼_제목으로_견준다(e2e_client):
    parent_id = e2e_client.post("/v1/schedules", json=WEEKLY_MONDAY).json()["id"]
    _rename_occurrence(e2e_client, parent_id, "2024-01-15T10:00:00Z", "이번 주 발표")

    assert _titles(e2e_client, "회의") == ["주간 회의"] * 4
    assert _titles(e2e_client, "발표") == ["이번 주 발표"]


@pytest.mark.e2e
def test_지운_회차는_제목이_맞아도_나오지_않는다(e2e_client):
    parent_id = e2e_client.post("/v1/schedules", json=WEEKLY_MONDAY).json()["id"]
    response = e2e_client.delete(f"/v1/schedules/{parent_id}", params={"instance_start": "2024-01-08T10:00:00Z"})
    assert response.status_code == 200

    assert _titles(e2e_client, "회의") == ["주간 회의"] * 4


@pytest.mark.e2e
def test_제목과_태그를_함께_주면_둘_다_맞는_일정만_나온다(e2e_client):
    group = e2e_client.post("/v1/tags/groups", json={"name": "업무", "color": "#123456"}).json()
    tag = e2e_client.post("/v1/tags", json={"name": "중요", "color": "#654321", "group_id": group["id"]}).json()
    _create(e2e_client, "보고서 초안", day=3, tag_ids=[tag["id"]])
    _create(e2e_client, "보고서 검토", day=4)
    _create(e2e_client, "중요 회의", day=5, tag_ids=[tag["id"]])

    assert _titles(e2e_client, "보고서", tag_ids=[tag["id"]]) == ["보고서 초안"]


@pytest.mark.e2e
def test_공유된_일정에도_제목_정규식을_적용한다(multi_user_e2e):
    owner = multi_user_e2e.as_user("user-a")
    viewer = multi_user_e2e.as_user("user-c")
    for title, day in (("팀 회식", 3), ("팀 회의", 4)):
        schedule_id = _create(owner, title, day=day)
        response = owner.put(f"/v1/visibility/schedule/{schedule_id}", json={"level": "public"})
        assert response.status_code == 200, response.text
    _create(viewer, "개인 회의", day=5)

    assert _titles(viewer, "회의", scope="shared") == ["팀 회의"]
    assert sorted(_titles(viewer, "회의", scope="all")) == ["개인 회의", "팀 회의"]


@pytest.mark.e2e
def test_내_일정과_공유_일정을_함께_조회해도_정규식은_한_번만_검사한다(multi_user_e2e):
    owner = multi_user_e2e.as_user("user-a")
    viewer = multi_user_e2e.as_user("user-c")
    schedule_id = _create(owner, "팀 회의")
    response = owner.put(f"/v1/visibility/schedule/{schedule_id}", json={"level": "public"})
    assert response.status_code == 200, response.text

    with patch.object(schedule_crud, "validate_title_pattern", wraps=schedule_crud.validate_title_pattern) as validate:
        assert _titles(viewer, "회의", scope="all") == ["팀 회의"]
        validate.assert_called_once()


@pytest.mark.e2e
def test_공유된_반복_일정도_제목을_바꾼_회차는_바꾼_제목으로_견준다(multi_user_e2e):
    owner = multi_user_e2e.as_user("user-a")
    viewer = multi_user_e2e.as_user("user-c")
    parent_id = owner.post("/v1/schedules", json=WEEKLY_MONDAY).json()["id"]
    response = owner.put(f"/v1/visibility/schedule/{parent_id}", json={"level": "public"})
    assert response.status_code == 200, response.text
    _rename_occurrence(owner, parent_id, "2024-01-15T10:00:00Z", "이번 주 발표")

    assert _titles(viewer, "회의", scope="shared") == ["주간 회의"] * 4
    assert _titles(viewer, "발표", scope="shared") == ["이번 주 발표"]


@pytest.mark.e2e
@pytest.mark.parametrize("pattern", ["(", "[a-", "a{2,1}"])
def test_해석할_수_없는_정규식이면_422다(e2e_client, pattern):
    _create(e2e_client, "회의")

    response = e2e_client.get("/v1/schedules", params={**RANGE, "title": pattern})

    assert response.status_code == 422
    assert "title pattern" in response.json()["message"]


@pytest.mark.e2e
@pytest.mark.parametrize("scope", ["mine", "shared", "all"])
def test_기간에_일정이_없어도_해석할_수_없는_정규식이면_422다(e2e_client, scope):
    response = e2e_client.get("/v1/schedules", params={**RANGE, "title": "(", "scope": scope})

    assert response.status_code == 422


@pytest.mark.e2e
@pytest.mark.parametrize("pattern", ["", "a" * 201])
def test_빈_정규식이나_200자를_넘는_정규식이면_422다(e2e_client, pattern):
    response = e2e_client.get("/v1/schedules", params={**RANGE, "title": pattern})

    assert response.status_code == 422


@pytest.mark.e2e
def test_200자_정규식은_받는다(e2e_client):
    _create(e2e_client, "a" * 200)

    assert _titles(e2e_client, "a" * 200) == ["a" * 200]


@pytest.mark.e2e
def test_정규식_특수문자가_든_제목은_이스케이프해_찾는다(e2e_client):
    _create(e2e_client, "1:1 (면담)", day=3)
    _create(e2e_client, "11 면담", day=4)

    assert _titles(e2e_client, r"1:1 \(면담\)") == ["1:1 (면담)"]


@pytest.mark.e2e
def test_title이_없으면_모든_일정이_나온다(e2e_client):
    _create(e2e_client, "하나", day=3)
    _create(e2e_client, "둘", day=4)

    response = e2e_client.get("/v1/schedules", params=RANGE)

    assert sorted(item["title"] for item in response.json()) == ["둘", "하나"]


@pytest.mark.e2e
@pytest.mark.skipif(not POSTGRESQL, reason="statement_timeout은 PostgreSQL에서만 건다")
def test_정규식_검사가_제한_시간을_넘으면_422이고_다음_요청은_그대로_된다(e2e_client, monkeypatch):
    monkeypatch.setattr(schedule_crud, "TITLE_PATTERN_TIMEOUT", "100ms")
    for day in range(1, 21):
        _create(e2e_client, "a" * 8000, day=day)

    response = e2e_client.get("/v1/schedules", params={**RANGE, "title": r"^(a+)\1+$"})

    assert response.status_code == 422
    assert "too long" in response.json()["message"]
    assert len(e2e_client.get("/v1/schedules", params={**RANGE, "title": "^a"}).json()) == 20


@pytest.mark.e2e
@pytest.mark.skipif(not POSTGRESQL, reason="PostgreSQL 정규식 문법")
def test_PostgreSQL에서_단어_경계는_y다(e2e_client):
    _create(e2e_client, "Weekly sync", day=3)
    _create(e2e_client, "syncing", day=4)

    assert _titles(e2e_client, r"\ysync\y") == ["Weekly sync"]


@pytest.mark.skipif(not POSTGRESQL, reason="PostgreSQL 트랜잭션별 statement_timeout")
def test_제목_검사_후_기존_쿼리_제한_시간을_복원한다(test_session):
    test_session.execute(text("SET LOCAL statement_timeout = '7s'"))
    schedule_crud.validate_title_pattern(test_session, "회의")

    assert test_session.execute(text("SHOW statement_timeout")).scalar_one() == "7s"
