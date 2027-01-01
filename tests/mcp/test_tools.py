"""MCP 도구 (app/mcp/registry.py, app/mcp/<도메인>/tools.py)

- 도구의 결과는 같은 사용자가 REST로 받는 응답을 도구의 결과 모양으로 줄인 것이다 (같은 서비스, 같은 DTO).
  결과 모양 자체는 tests/mcp/test_results.py
- 입력 검증은 REST와 같다 (날짜 형식, 시각 순서, 모르는 필드, 서비스의 검증)
- 목록은 limit·offset으로 나눠 준다
"""
import pytest

from app.mcp.common.dto import PAGE_LIMIT_MAX
from app.mcp.common.result import compact
from app.mcp.todo.service import slim_todo
from tests.mcp.conftest import END, RANGE, START


def _schedule(mcp, **fields) -> dict:
    return mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END, **fields}})


# ============ 일정 ============

def test_일정을_만들고_조회한_결과는_REST의_조회와_같다(mcp, rest):
    created = _schedule(mcp, description="설명")
    assert created["title"] == "회의"

    got = mcp.ok("get_schedule", {"schedule_id": created["id"]})
    assert got == compact(rest.get(f"/v1/schedules/{created['id']}"))


def test_시간대를_주면_REST와_같은_시간대로_돌려준다(mcp, rest):
    created = _schedule(mcp)
    got = mcp.ok("get_schedule", {"schedule_id": created["id"], "timezone": "Asia/Seoul"})
    assert got["start_time"] == "2024-01-01T19:00:00+0900"
    assert got == compact(rest.get(f"/v1/schedules/{created['id']}", timezone="Asia/Seoul"))


def test_만든_결과는_REST의_만들기_응답과_같은_모양이다(mcp, rest):
    created = _schedule(mcp)
    r = rest.post("/v1/schedules", {"title": "회의", "start_time": START, "end_time": END})
    assert r.status_code == 201
    expected = compact(r.json())
    assert set(created) == set(expected)
    assert {k: v for k, v in created.items() if k not in ("id", "created_at")} == {
        k: v for k, v in expected.items() if k not in ("id", "created_at")
    }


def test_기간으로_찾은_목록은_REST의_목록과_같다(mcp, rest):
    _schedule(mcp, title="하나")
    _schedule(mcp, title="둘", start_time="2024-01-05T10:00:00Z", end_time="2024-01-05T11:00:00Z")
    _schedule(mcp, title="범위 밖", start_time="2024-03-01T10:00:00Z", end_time="2024-03-01T11:00:00Z")

    page = mcp.ok("list_schedules", {**RANGE, "scope": "all"})
    assert page["items"] == compact(rest.get("/v1/schedules", **RANGE, scope="all"))
    assert sorted(item["title"] for item in page["items"]) == ["둘", "하나"]
    assert (page["total"], page["next_offset"]) == (2, None)


def test_제목_정규식으로_찾은_목록은_REST의_목록과_같다(mcp, rest):
    _schedule(mcp, title="치과 예약")
    _schedule(mcp, title="보고서 제출", start_time="2024-01-05T10:00:00Z", end_time="2024-01-05T11:00:00Z")

    page = mcp.ok("list_schedules", {**RANGE, "title": "^보고"})
    assert page["items"] == compact(rest.get("/v1/schedules", **RANGE, title="^보고"))
    assert [item["title"] for item in page["items"]] == ["보고서 제출"]
    assert mcp.error("list_schedules", {**RANGE, "title": "("})["status_code"] == 422


def test_반복_일정의_회차를_조회하고_그_회차만_바꾸고_지운다(mcp, rest):
    series = _schedule(mcp, title="주간", recurrence_rule="FREQ=WEEKLY;BYDAY=MO")
    occurrences = mcp.ok("list_schedules", RANGE)["items"]
    assert len(occurrences) == 5
    second = occurrences[1]
    assert second["parent_id"] == series["id"]

    ref = {"schedule_id": series["id"], "instance_start": second["instance_start"]}
    got = mcp.ok("get_schedule", ref)
    expected = compact(rest.get(f"/v1/schedules/{series['id']}", instance_start=second["instance_start"]))
    # 회차의 id는 조회할 때마다 새로 만든다
    assert {k: v for k, v in got.items() if k != "id"} == {k: v for k, v in expected.items() if k != "id"}

    changed = mcp.ok("update_schedule", {**ref, "changes": {"title": "이번 주만"}})
    assert changed["title"] == "이번 주만"
    titles = [item["title"] for item in mcp.ok("list_schedules", RANGE)["items"]]
    assert titles.count("이번 주만") == 1 and titles.count("주간") == 4

    third = mcp.ok("list_schedules", RANGE)["items"][2]
    assert mcp.ok("delete_schedule", {"schedule_id": series["id"], "instance_start": third["instance_start"]}) == {
        "ok": True,
    }
    assert len(mcp.ok("list_schedules", RANGE)["items"]) == 4


def test_UNTIL을_UTC로_적은_반복_일정은_그_시각의_회차까지_목록에_나온다(mcp):
    series = _schedule(mcp, recurrence_rule="FREQ=WEEKLY;BYDAY=MO;UNTIL=20240115T100000Z")
    occurrences = mcp.ok("list_schedules", RANGE)["items"]
    assert {item["parent_id"] for item in occurrences} == {series["id"]}
    assert [item["instance_start"] for item in occurrences] == [
        "2024-01-01T10:00:00+0000", "2024-01-08T10:00:00+0000", "2024-01-15T10:00:00+0000",
    ]


def test_일정을_바꾸고_지운다(mcp, rest):
    created = _schedule(mcp)
    changed = mcp.ok("update_schedule", {"schedule_id": created["id"], "changes": {"title": "바뀐 회의", "description": None}})
    assert changed["title"] == "바뀐 회의"
    assert rest.get(f"/v1/schedules/{created['id']}")["title"] == "바뀐 회의"

    assert mcp.ok("delete_schedule", {"schedule_id": created["id"]}) == {"ok": True}
    assert mcp.error("get_schedule", {"schedule_id": created["id"]})["status_code"] == 404


def test_일정과_함께_할_일을_만들_수_있다(mcp):
    created = _schedule(mcp, create_todo_options={})
    assert created["source_todo_id"] is not None
    todo = mcp.ok("get_todo", {"todo_id": created["source_todo_id"]})
    assert [schedule["id"] for schedule in todo["schedules"]] == [created["id"]]


# ============ 할 일 ============

def test_할_일을_만들고_조회한_결과는_REST의_조회와_같다(mcp, rest):
    created = mcp.ok("create_todo", {"todo": {"title": "보고서", "deadline": "2024-02-01T09:00:00Z"}})
    assert created["status"] == "SCHEDULED"
    assert len(created["schedules"]) == 1

    got = mcp.ok("get_todo", {"todo_id": created["id"], "timezone": "+09:00"})
    assert got == compact(slim_todo(rest.get(f"/v1/todos/{created['id']}", timezone="+09:00")))


def test_할_일_목록은_REST의_목록과_같다(mcp, rest):
    parent = mcp.ok("create_todo", {"todo": {"title": "상위"}})
    mcp.ok("create_todo", {"todo": {"title": "하위", "parent_id": parent["id"]}})
    mcp.ok("create_todo", {"todo": {"title": "마감", "deadline": "2024-02-01T09:00:00Z"}})

    page = mcp.ok("list_todos", {"scope": "all"})
    assert page["items"] == [compact(slim_todo(item)) for item in rest.get("/v1/todos", scope="all")]
    assert page["total"] == 3


def test_상태와_마감으로_거른_할_일_목록은_REST의_목록과_같다(mcp, rest):
    parent = mcp.ok("create_todo", {"todo": {"title": "상위"}})
    mcp.ok("create_todo", {"todo": {"title": "이번 주", "parent_id": parent["id"], "deadline": "2024-02-01T09:00:00Z"}})
    mcp.ok("create_todo", {"todo": {"title": "다음 주", "deadline": "2024-02-08T09:00:00Z"}})
    mcp.ok("create_todo", {"todo": {"title": "마감 없음"}})
    week = {"deadline_start": "2024-01-29T00:00:00+09:00", "deadline_end": "2024-02-05T00:00:00+09:00"}

    page = mcp.ok("list_todos", {**week, "status": ["SCHEDULED"]})
    assert page["items"] == [
        compact(slim_todo(item)) for item in rest.get("/v1/todos", **week, status=["SCHEDULED"])
    ]
    assert [(todo["title"], todo["include_reason"]) for todo in page["items"]] == [
        ("상위", "ANCESTOR"), ("이번 주", "MATCH"),
    ]


def test_모르는_상태로_거르면_REST와_같은_입력_오류다(mcp, rest):
    error = mcp.error("list_todos", {"status": ["FINISHED"]})
    assert error["status_code"] == 422
    assert error["detail"][0]["loc"] == ["query", "status", 0]


def test_할_일을_완료하고_지운다(mcp, rest):
    todo = mcp.ok("create_todo", {"todo": {"title": "끝낼 일"}})
    done = mcp.ok("update_todo", {"todo_id": todo["id"], "changes": {"status": "DONE"}})
    assert done["status"] == "DONE"
    assert rest.get(f"/v1/todos/{todo['id']}")["status"] == "DONE"

    assert mcp.ok("delete_todo", {"todo_id": todo["id"]}) == {"ok": True}
    assert mcp.error("get_todo", {"todo_id": todo["id"]})["status_code"] == 404


def test_마감_일정이_있는_할_일은_정책_없이_지우면_REST와_같이_거절한다(mcp, rest):
    todo = mcp.ok("create_todo", {"todo": {"title": "마감 있음", "deadline": "2024-02-01T09:00:00Z"}})
    refused = mcp.error("delete_todo", {"todo_id": todo["id"]})
    r = rest.delete(f"/v1/todos/{todo['id']}")
    assert (refused["status_code"], refused["detail"]) == (r.status_code, r.json()["message"])

    assert mcp.ok("delete_todo", {"todo_id": todo["id"], "linked_schedule_policy": "delete"}) == {"ok": True}
    assert mcp.ok("list_schedules", {"start_date": "2024-02-01T00:00:00Z", "end_date": "2024-02-02T00:00:00Z"})[
        "items"] == []


def test_마감을_지우는_변경은_정책이_있어야_한다(mcp):
    todo = mcp.ok("create_todo", {"todo": {"title": "마감 있음", "deadline": "2024-02-01T09:00:00Z"}})
    assert mcp.error("update_todo", {"todo_id": todo["id"], "changes": {"deadline": None}})["status_code"] == 422
    cleared = mcp.ok("update_todo", {
        "todo_id": todo["id"], "changes": {"deadline": None, "linked_schedule_policy": "unlink"},
    })
    assert "deadline" not in cleared


def test_할_일을_만들거나_바꿀_때_schedule_id로_있는_일정에_연결한다(mcp, rest):
    first = _schedule(mcp)
    created = mcp.ok("create_todo", {"todo": {"title": "회의 준비", "schedule_id": first["id"]}})
    assert created == compact(slim_todo(rest.get(f"/v1/todos/{created['id']}")))
    assert [schedule["id"] for schedule in created["schedules"]] == [first["id"]]
    assert created["deadline"] == first["start_time"]

    second = _schedule(mcp, start_time="2024-01-02T10:00:00Z", end_time="2024-01-02T11:00:00Z")
    refused = mcp.error("update_todo", {"todo_id": created["id"], "changes": {"schedule_id": second["id"]}})
    assert refused["status_code"] == 422
    moved = mcp.ok("update_todo", {
        "todo_id": created["id"], "changes": {"schedule_id": second["id"], "linked_schedule_policy": "unlink"},
    })
    assert [schedule["id"] for schedule in moved["schedules"]] == [second["id"]]
    assert moved["deadline"] == second["start_time"]
    assert len(mcp.ok("list_schedules", RANGE)["items"]) == 2


# ============ 나눠 받기 ============

def test_목록은_limit와_offset으로_나눠_받는다(mcp):
    for title in ("하나", "둘", "셋"):
        mcp.ok("create_todo", {"todo": {"title": title}})

    first = mcp.ok("list_todos", {"limit": 2})
    assert (len(first["items"]), first["total"], first["next_offset"]) == (2, 3, 2)
    rest_page = mcp.ok("list_todos", {"limit": 2, "offset": first["next_offset"]})
    assert (len(rest_page["items"]), rest_page["next_offset"]) == (1, None)
    whole = mcp.ok("list_todos")["items"]
    assert first["items"] + rest_page["items"] == whole


@pytest.mark.parametrize("page", [{"limit": 0}, {"limit": PAGE_LIMIT_MAX + 1}, {"offset": -1}])
def test_범위를_벗어난_limit와_offset은_입력_오류다(mcp, page):
    assert mcp.error("list_todos", page)["status_code"] == 422


def test_limit의_기본값과_최댓값(mcp):
    from app.mcp.common.dto import PAGE_LIMIT_DEFAULT

    for index in range(PAGE_LIMIT_DEFAULT + 1):
        mcp.ok("create_todo", {"todo": {"title": f"할 일 {index}"}})
    page = mcp.ok("list_todos")
    assert (len(page["items"]), page["next_offset"]) == (PAGE_LIMIT_DEFAULT, PAGE_LIMIT_DEFAULT)
    assert len(mcp.ok("list_todos", {"limit": PAGE_LIMIT_MAX})["items"]) == PAGE_LIMIT_DEFAULT + 1


# ============ 입력 검증 (REST와 같다) ============

def _error_types(detail: list) -> list:
    """오류 종류와 본문 안의 위치 (REST는 body, 도구는 인자 이름 아래)"""
    return [(error["type"], tuple(error["loc"][1:])) for error in detail]


@pytest.mark.parametrize(
    "fields",
    [
        {"start_time": "2024-13-01T10:00:00Z"},
        {"start_time": "내일 아침"},
        {"end_time": "2024-01-01T09:00:00Z"},
        {"title": None},
        {"recurrence_rule": ""},
        {"state": "DONE"},
        {"tag_ids": ["not-a-uuid"]},
    ],
    ids=["없는_날짜", "날짜가_아닌_글", "끝이_시작보다_앞", "제목_없음", "빈_RRULE", "없는_상태", "uuid가_아닌_태그"],
)
def test_일정_입력이_틀리면_REST와_같은_검증_오류다(mcp, rest, db_sessions, fields):
    body = {"title": "회의", "start_time": START, "end_time": END, **fields}
    r = rest.post("/v1/schedules", body)
    assert r.status_code == 422
    rest_opened = len(db_sessions.opened)

    refused = mcp.error("create_schedule", {"schedule": body})
    assert refused["status_code"] == 422
    assert _error_types(refused["detail"]) == _error_types(r.json()["detail"])
    # 검증은 REST 경로가 하므로 DB 세션도 REST 요청만큼 연다
    assert len(db_sessions.opened) - rest_opened == rest_opened


def test_서비스의_검증_오류는_REST와_같은_상태와_내용이다(mcp, rest):
    body = {"title": "회의", "start_time": START, "end_time": END, "recurrence_rule": "FREQ=SOMETIMES"}
    r = rest.post("/v1/schedules", body)
    refused = mcp.error("create_schedule", {"schedule": body})
    assert (refused["status_code"], refused["detail"]) == (r.status_code, r.json()["message"])


def test_틀린_시간대는_REST와_같은_오류이고_아무것도_만들지_않는다(mcp, rest):
    r = rest.get("/v1/todos")
    refused = mcp.error("create_todo", {"todo": {"title": "시간대"}, "timezone": "Mars/Base"})
    expected = rest.post("/v1/todos", {"title": "시간대"}, timezone="Mars/Base")
    assert (refused["status_code"], refused["detail"]) == (expected.status_code, expected.json()["message"])
    assert rest.get("/v1/todos") == r


def test_모르는_인자는_REST에_보내지_않고_그_위치를_담은_입력_오류다(mcp, rest, db_sessions):
    refused = mcp.error("create_todo", {"todo": {"title": "모르는 필드", "color": "red"}, "priority": "high"})
    assert refused["status_code"] == 422
    assert [(error["type"], error["loc"]) for error in refused["detail"]] == [
        ("extra_forbidden", ["todo", "color"]), ("extra_forbidden", ["priority"]),
    ]
    assert db_sessions.opened == []
    assert rest.get("/v1/todos") == []


def test_본문_안의_객체에_있는_모르는_인자도_입력_오류다(mcp, rest):
    body = {"title": "회의", "start_time": START, "end_time": END, "create_todo_options": {"color": "red"}}
    refused = mcp.error("create_schedule", {"schedule": body})
    assert [error["loc"] for error in refused["detail"]] == [["schedule", "create_todo_options", "color"]]
    assert rest.get("/v1/schedules", **RANGE) == []


def test_REST가_받지_않는_source_todo_id는_모르는_인자로_거절한다(mcp, rest):
    body = {"title": "회의", "start_time": START, "end_time": END,
            "source_todo_id": "00000000-0000-0000-0000-000000000001"}
    assert rest.post("/v1/schedules", body).status_code == 422
    refused = mcp.error("create_schedule", {"schedule": body})
    assert [(error["type"], error["loc"]) for error in refused["detail"]] == [
        ("extra_forbidden", ["schedule", "source_todo_id"]),
    ]


def test_null인_인자와_빈_본문도_모르는_키가_없으면_REST가_검증한다(mcp, rest):
    assert mcp.ok("list_todos", {"tag_ids": None, "timezone": None})["items"] == []
    refused = mcp.error("create_todo", {"todo": {}})
    expected = rest.post("/v1/todos", {})
    assert (refused["status_code"], _error_types(refused["detail"])) == (422, _error_types(expected.json()["detail"]))


@pytest.mark.parametrize(
    "arguments",
    [{}, {"schedule_id": "abc"}, {"schedule_id": None}, {"schedule_id": 1}],
    ids=["id_없음", "uuid가_아님", "null", "숫자"],
)
def test_id가_없거나_uuid가_아니면_입력_오류다(mcp, arguments):
    assert mcp.error("get_schedule", arguments)["status_code"] == 422


def test_인자가_객체가_아니면_프로토콜_오류다(mcp):
    r = mcp.post("tools/call", {"name": "list_todos", "arguments": ["x"]})
    assert r.status_code == 400
