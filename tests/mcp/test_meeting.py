"""MCP 미팅 도구 (app/mcp/meeting/)

- 도구의 결과는 같은 사용자가 REST로 받는 응답을 도구의 결과 모양으로 줄인 것이다
- daily는 start_time·end_time을 00:00으로, weekly는 그에 더해 end_date를 start_date + 6일로 채운다
- 방식이 채우는 필드를 함께 주면 422다. hourly는 채우지 않고, 그 밖의 검증은 REST가 한다
- MCP_APP_URL이 있으면 미팅 결과(목록이면 항목마다)에 url(<MCP_APP_URL>/meetings/<id>)이 있다. full: true여도 있고,
  비어 있으면 없다. REST 응답과 미팅이 아닌 결과에는 없다
- 참여(join_meeting)는 회원당 참여자 하나를 돌려주고, 그 참여자로 가능 시간 전체를 바꾼다(set_meeting_availability).
  참여자별 답과 결과는 REST의 응답과 같고, 볼 수 없는 미팅은 참여·답·결과 모두 없는 미팅과 같다
"""
import json

import pytest

from app.mcp.common.result import compact
from tests.mcp.test_tools import rest  # noqa: F401 (픽스처)

BASE = {"title": "팀 회식", "timezone": "Asia/Seoul"}


def _create(mcp, **fields) -> dict:
    return mcp.ok("create_meeting", {"meeting": {**BASE, **fields}})


def test_날짜별_미팅은_시각을_하루_전체로_채운다(mcp):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    assert (created["start_time"], created["end_time"]) == ("00:00:00", "00:00:00")


def test_요일별_미팅은_시각과_7일째_종료일을_채운다(mcp):
    created = _create(mcp, mode="weekly", start_date="2026-12-14")
    assert (created["end_date"], created["start_time"], created["end_time"]) == ("2026-12-20", "00:00:00", "00:00:00")


def test_시간별_미팅은_채우지_않아_시각이_없으면_REST가_요구한다(mcp):
    error = mcp.error("create_meeting", {"meeting": {**BASE, "mode": "hourly", "start_date": "2026-12-14",
                                                     "end_date": "2026-12-15"}})
    assert error["status_code"] == 422
    assert {item["loc"][-1] for item in error["detail"]} == {"start_time", "end_time"}


def test_시간별_미팅은_준_시각_그대로다(mcp):
    created = _create(mcp, mode="hourly", start_date="2026-12-14", end_date="2026-12-15",
                      start_time="09:00", end_time="18:00")
    assert (created["start_time"], created["end_time"]) == ("09:00:00", "18:00:00")


def _refused_fields(error: dict) -> list:
    return [(item["loc"], item["msg"]) for item in error["detail"]]


def test_날짜별_미팅에_시각을_주면_만들지_않는다(mcp):
    error = mcp.error("create_meeting", {"meeting": {**BASE, "mode": "daily", "start_date": "2026-12-14",
                                                     "end_date": "2026-12-20", "start_time": "00:00"}})
    assert error["status_code"] == 422
    assert _refused_fields(error) == [
        (["meeting"], "Value error, start_time must not be given with mode daily: they are set by the mode"),
    ]
    assert mcp.ok("list_meetings")["items"] == []


def test_요일별_미팅에_종료일을_주면_만들지_않는다(mcp):
    error = mcp.error("create_meeting", {"meeting": {**BASE, "mode": "weekly", "start_date": "2026-12-14",
                                                     "end_date": "2026-12-20"}})
    assert _refused_fields(error) == [
        (["meeting"], "Value error, end_date must not be given with mode weekly: they are set by the mode"),
    ]


def test_요일별_미팅의_시작일이_날짜가_아니면_422다(mcp):
    error = mcp.error("create_meeting", {"meeting": {**BASE, "mode": "weekly", "start_date": "다음 주 월요일"}})
    assert error["status_code"] == 422
    assert error["detail"][0]["loc"] == ["meeting", "start_date"]


def test_없는_방식은_REST와_같은_종류의_오류다(mcp, rest):
    body = {**BASE, "mode": "monthly", "start_date": "2026-12-14", "end_date": "2026-12-20",
            "start_time": "00:00", "end_time": "00:00"}
    error = mcp.error("create_meeting", {"meeting": body})
    r = rest.post("/v1/meetings", body)
    assert error["status_code"] == r.status_code == 422
    assert [item["type"] for item in error["detail"]] == [item["type"] for item in r.json()["detail"]]


def test_날짜별_미팅의_기간_규칙은_REST가_판정한다(mcp, rest):
    body = {**BASE, "mode": "daily", "start_date": "2026-12-14", "end_date": "2027-06-14"}
    error = mcp.error("create_meeting", {"meeting": body})
    r = rest.post("/v1/meetings", {**body, "start_time": "00:00", "end_time": "00:00"})
    assert error["status_code"] == r.status_code == 422
    assert [item["msg"] for item in error["detail"]] == [item["msg"] for item in r.json()["detail"]]


def test_만든_미팅을_조회하면_REST의_조회와_같다(mcp, rest):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    got = mcp.ok("get_meeting", {"meeting_id": created["id"]})
    expected = rest.get(f"/v1/meetings/{created['id']}")
    assert expected["owner_id"] == "member-1"
    assert got == compact(expected)


def test_미팅_목록은_REST의_목록과_같다(mcp, rest):
    _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    _create(mcp, title="주간 회의", mode="weekly", start_date="2026-12-14")
    listed = mcp.ok("list_meetings", {"timezone": "Asia/Seoul"})
    expected = compact(rest.get("/v1/meetings", timezone="Asia/Seoul"))
    assert listed == {"items": expected, "total": 2, "next_offset": None}
    assert listed["total"] == 2


def test_시간별을_날짜별로_바꾸면_시각을_하루_전체로_채운다(mcp):
    created = _create(mcp, mode="hourly", start_date="2026-12-14", end_date="2026-12-15",
                      start_time="09:00", end_time="18:00")
    changed = mcp.ok("update_meeting", {"meeting_id": created["id"], "changes": {"mode": "daily"}})
    assert (changed["mode"], changed["start_time"], changed["end_time"]) == ("daily", "00:00:00", "00:00:00")


def test_요일별로_바꿀_때는_시작일을_함께_줘야_한다(mcp):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    error = mcp.error("update_meeting", {"meeting_id": created["id"], "changes": {"mode": "weekly"}})
    assert _refused_fields(error) == [(["changes"], "Value error, start_date is required with mode weekly")]
    changed = mcp.ok("update_meeting", {"meeting_id": created["id"],
                                        "changes": {"mode": "weekly", "start_date": "2026-12-21"}})
    assert (changed["mode"], changed["start_date"], changed["end_date"]) == ("weekly", "2026-12-21", "2026-12-27")


def test_방식을_바꾸지_않으면_시각을_건드리지_않는다(mcp):
    created = _create(mcp, mode="hourly", start_date="2026-12-14", end_date="2026-12-15",
                      start_time="09:00", end_time="18:00")
    changed = mcp.ok("update_meeting", {"meeting_id": created["id"], "changes": {"title": "바뀐 회식"}})
    assert (changed["title"], changed["start_time"], changed["end_time"]) == ("바뀐 회식", "09:00:00", "18:00:00")


def test_미팅을_지우면_조회는_404다(mcp):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    assert mcp.ok("delete_meeting", {"meeting_id": created["id"]}) == {"ok": True}
    assert mcp.error("get_meeting", {"meeting_id": created["id"]})["status_code"] == 404


def test_다른_회원의_비공개_미팅은_없는_것과_같다(mcp, other):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    missing = other.error("get_meeting", {"meeting_id": "00000000-0000-0000-0000-000000000000"})
    assert other.error("get_meeting", {"meeting_id": created["id"]}) == missing
    assert missing["status_code"] == 404
    assert other.error("update_meeting", {"meeting_id": created["id"], "changes": {"title": "남의 것"}})[
        "status_code"] == 404
    assert other.error("delete_meeting", {"meeting_id": created["id"]})["status_code"] == 404
    assert mcp.ok("get_meeting", {"meeting_id": created["id"]})["title"] == "팀 회식"


def test_읽기_scope만_있으면_미팅을_만들지_못한다(reader):
    r = reader.call("create_meeting", {"meeting": {**BASE, "mode": "daily", "start_date": "2026-12-14",
                                                   "end_date": "2026-12-20"}})
    assert r.status_code == 403


def test_도구_정의에서_채우는_필드는_필수가_아니다(mcp):
    tools = {tool["name"]: tool for tool in mcp.post("tools/list").json()["result"]["tools"]}
    required = tools["create_meeting"]["inputSchema"]["properties"]["meeting"]["required"]
    assert not {"end_date", "start_time", "end_time"} & set(required)
    assert {"title", "start_date", "timezone", "mode"} <= set(required)
    assert tools["get_meeting"]["annotations"]["readOnlyHint"] is True
    assert tools["delete_meeting"]["annotations"]["destructiveHint"] is True


# ============ 공유 링크 (url) ============

APP = "https://app.example.com"


@pytest.fixture
def app_url(mcp_on):
    mcp_on("MCP_APP_URL", APP)
    return APP


def _link(meeting_id: str) -> str:
    return f"{APP}/meetings/{meeting_id}"


def test_앱_주소가_있으면_만들기_조회_바꾸기_목록의_미팅에_공유_링크가_있다(mcp, app_url):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    other = _create(mcp, title="주간 회의", mode="weekly", start_date="2026-12-14")
    assert created["url"] == _link(created["id"])
    assert mcp.ok("get_meeting", {"meeting_id": created["id"]})["url"] == _link(created["id"])
    changed = mcp.ok("update_meeting", {"meeting_id": created["id"], "changes": {"title": "바뀐 회식"}})
    assert changed["url"] == _link(created["id"])
    items = mcp.ok("list_meetings")["items"]
    assert {item["id"]: item["url"] for item in items} == {
        created["id"]: _link(created["id"]), other["id"]: _link(other["id"]),
    }


def test_앱_주소가_슬래시로_끝나도_공유_링크에_슬래시가_겹치지_않는다(mcp, mcp_on):
    mcp_on("MCP_APP_URL", APP + "/")
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    assert created["url"] == _link(created["id"])
    assert mcp.ok("list_meetings")["items"][0]["url"] == _link(created["id"])


def test_앱_주소가_비어_있으면_미팅_결과에_공유_링크가_없다(mcp, mcp_on):
    mcp_on("MCP_APP_URL", "")
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    changed = mcp.ok("update_meeting", {"meeting_id": created["id"], "changes": {"title": "바뀐 회식"}})
    results = [
        created, changed,
        mcp.ok("get_meeting", {"meeting_id": created["id"]}),
        mcp.ok("get_meeting", {"meeting_id": created["id"], "full": True}),
        *mcp.ok("list_meetings")["items"],
        *mcp.ok("list_meetings", {"full": True})["items"],
    ]
    for result in results:
        assert "url" not in result, result


def test_full로_조회해도_공유_링크가_있고_나머지는_REST의_응답_그대로다(mcp, rest, app_url):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    got = mcp.ok("get_meeting", {"meeting_id": created["id"], "full": True})
    listed = mcp.ok("list_meetings", {"full": True})["items"]
    assert got == {**rest.get(f"/v1/meetings/{created['id']}"), "url": _link(created["id"])}
    assert listed == [{**item, "url": _link(item["id"])} for item in rest.get("/v1/meetings")]


def test_앱_주소가_있어도_REST의_미팅_응답에는_공유_링크가_없다(mcp, rest, app_url):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    assert "url" not in rest.get(f"/v1/meetings/{created['id']}")
    assert all("url" not in item for item in rest.get("/v1/meetings"))


def test_앱_주소가_있어도_미팅을_지운_결과는_그대로다(mcp, app_url):
    created = _create(mcp, mode="daily", start_date="2026-12-14", end_date="2026-12-20")
    assert mcp.ok("delete_meeting", {"meeting_id": created["id"]}) == {"ok": True}


def test_앱_주소가_있어도_미팅이_아닌_도구의_결과에는_공유_링크가_없다(mcp, app_url):
    todo = mcp.ok("create_todo", {"todo": {"title": "보고서", "deadline": "2026-12-14T09:00:00Z"}})
    schedule = mcp.ok("create_schedule", {"schedule": {
        "title": "회의", "start_time": "2026-12-14T09:00:00Z", "end_time": "2026-12-14T10:00:00Z",
    }})
    results = [
        todo, schedule,
        mcp.ok("get_todo", {"todo_id": todo["id"]}),
        mcp.ok("get_schedule", {"schedule_id": schedule["id"], "full": True}),
        mcp.ok("list_todos"), mcp.ok("list_todos", {"full": True}),
        mcp.ok("list_schedules", {"start_date": "2026-12-01T00:00:00Z", "end_date": "2027-01-01T00:00:00Z"}),
        mcp.ok("list_todo_groups"), mcp.ok("list_tag_groups"),
    ]
    assert "url" not in json.dumps(results)


# ============ 참여·가능 시간·결과 ============

HOURLY = {"mode": "hourly", "start_date": "2026-12-14", "end_date": "2026-12-15", "start_time": "09:00",
          "end_time": "11:00", "time_slot_minutes": 60}


def _slot(start: str, end: str, kind: str = "available") -> dict:
    return {"start_time": f"2026-12-{start}:00+09:00", "end_time": f"2026-12-{end}:00+09:00", "kind": kind}


def _join(mcp, meeting_id: str, name: str = "나") -> dict:
    return mcp.ok("join_meeting", {"meeting_id": meeting_id, "participant": {"display_name": name}})


def _counts(result: dict) -> list[tuple[str, int, int]]:
    return [(cell["start_time"], cell["count"], cell["unavailable_count"]) for cell in result["availability_grid"]]


def _share(rest, meeting_id: str) -> None:
    r = rest.put(f"/v1/visibility/meeting/{meeting_id}", {"level": "public"})
    assert r.status_code == 200, r.text


def test_참여해_가능_시간을_넣으면_결과에_세고_REST의_결과와_같다(mcp, rest):
    meeting = _create(mcp, **HOURLY)
    me = _join(mcp, meeting["id"])
    slots = mcp.ok("set_meeting_availability", {
        "meeting_id": meeting["id"], "participant_id": me["id"],
        "time_slots": [_slot("14T09:00", "14T11:00"), _slot("15T09:00", "15T10:00", "unavailable")],
    })
    assert [slot["kind"] for slot in slots] == ["available", "unavailable"]

    result = mcp.ok("get_meeting_result", {"meeting_id": meeting["id"], "timezone": "Asia/Seoul"})
    assert result == compact(rest.get(f"/v1/meetings/{meeting['id']}/result", timezone="Asia/Seoul"))
    assert result["participant_count"] == 1
    assert _counts(result) == [
        ("2026-12-14T09:00:00+0900", 1, 0), ("2026-12-14T10:00:00+0900", 1, 0),
        ("2026-12-15T09:00:00+0900", 0, 1), ("2026-12-15T10:00:00+0900", 0, 0),
    ]
    availability = mcp.ok("get_meeting_availability", {"meeting_id": meeting["id"]})
    assert availability["items"] == compact(rest.get(f"/v1/meetings/{meeting['id']}/availability"))
    assert availability["items"][0]["participant"]["id"] == me["id"]


def test_다시_참여하면_같은_참여자이고_이름만_바뀐다(mcp):
    meeting = _create(mcp, **HOURLY)
    first = _join(mcp, meeting["id"], "처음 이름")
    again = _join(mcp, meeting["id"], "바뀐 이름")
    assert again["id"] == first["id"]
    assert again["display_name"] == "바뀐 이름"


def test_가능_시간은_보낸_목록으로_바뀌고_빈_목록이면_모두_지운다(mcp):
    meeting = _create(mcp, **HOURLY)
    me = _join(mcp, meeting["id"])
    args = {"meeting_id": meeting["id"], "participant_id": me["id"]}
    mcp.ok("set_meeting_availability", {**args, "time_slots": [_slot("14T09:00", "14T11:00")]})
    mcp.ok("set_meeting_availability", {**args, "time_slots": [_slot("15T09:00", "15T10:00")]})
    result = mcp.ok("get_meeting_result", {"meeting_id": meeting["id"], "timezone": "Asia/Seoul"})
    assert [cell for cell in _counts(result) if cell[1]] == [("2026-12-15T09:00:00+0900", 1, 0)]

    assert mcp.ok("set_meeting_availability", {**args, "time_slots": []}) == []
    assert mcp.ok("get_meeting_availability", {"meeting_id": meeting["id"]})["items"][0]["time_slots"] == []


def test_가능과_불가능이_겹치면_422이고_넣어_둔_답은_그대로다(mcp):
    meeting = _create(mcp, **HOURLY)
    me = _join(mcp, meeting["id"])
    args = {"meeting_id": meeting["id"], "participant_id": me["id"]}
    mcp.ok("set_meeting_availability", {**args, "time_slots": [_slot("14T09:00", "14T10:00")]})

    error = mcp.error("set_meeting_availability", {**args, "time_slots": [
        _slot("14T09:00", "14T11:00"), _slot("14T10:00", "14T11:00", "unavailable")]})
    assert error["status_code"] == 422
    [answer] = mcp.ok("get_meeting_availability", {"meeting_id": meeting["id"]})["items"]
    assert len(answer["time_slots"]) == 1


def test_공개된_미팅에는_다른_회원도_참여해_답하고_결과를_본다(mcp, other, rest):
    meeting = _create(mcp, **HOURLY)
    _share(rest, meeting["id"])
    for caller in (mcp, other):
        participant = _join(caller, meeting["id"])
        caller.ok("set_meeting_availability", {"meeting_id": meeting["id"], "participant_id": participant["id"],
                                               "time_slots": [_slot("14T09:00", "14T10:00")]})

    result = other.ok("get_meeting_result", {"meeting_id": meeting["id"], "timezone": "Asia/Seoul"})
    assert result["participant_count"] == 2
    assert _counts(result)[0] == ("2026-12-14T09:00:00+0900", 2, 0)
    assert len(other.ok("get_meeting_availability", {"meeting_id": meeting["id"]})["items"]) == 2


def test_다른_회원의_참여자로는_답을_넣지_못하고_그_답은_그대로다(mcp, other, rest):
    meeting = _create(mcp, **HOURLY)
    _share(rest, meeting["id"])
    me = _join(mcp, meeting["id"])
    mcp.ok("set_meeting_availability", {"meeting_id": meeting["id"], "participant_id": me["id"],
                                        "time_slots": [_slot("14T09:00", "14T10:00")]})
    _join(other, meeting["id"], "남")

    error = other.error("set_meeting_availability", {"meeting_id": meeting["id"], "participant_id": me["id"],
                                                     "time_slots": []})
    assert error["status_code"] == 404
    answers = {a["participant"]["id"]: a["time_slots"] for a in
               mcp.ok("get_meeting_availability", {"meeting_id": meeting["id"]})["items"]}
    assert len(answers[me["id"]]) == 1


def test_다른_회원의_비공개_미팅에는_참여도_답도_결과도_없는_것과_같다(mcp, other):
    meeting = _create(mcp, **HOURLY)
    me = _join(mcp, meeting["id"])
    missing = other.error("get_meeting_result", {"meeting_id": "00000000-0000-0000-0000-000000000000"})
    assert missing["status_code"] == 404

    assert other.error("get_meeting_result", {"meeting_id": meeting["id"]}) == missing
    assert other.error("get_meeting_availability", {"meeting_id": meeting["id"]})["status_code"] == 404
    assert other.error("join_meeting", {"meeting_id": meeting["id"],
                                        "participant": {"display_name": "남"}})["status_code"] == 404
    assert other.error("set_meeting_availability", {"meeting_id": meeting["id"], "participant_id": me["id"],
                                                    "time_slots": []})["status_code"] == 404
    assert mcp.ok("get_meeting_result", {"meeting_id": meeting["id"]})["participant_count"] == 1


def test_읽기_scope만_있으면_결과는_보고_답은_넣지_못한다(mcp, reader):
    meeting = _create(mcp, **HOURLY)
    me = _join(mcp, meeting["id"])
    assert reader.ok("get_meeting_result", {"meeting_id": meeting["id"]})["participant_count"] == 1
    assert reader.call("join_meeting", {"meeting_id": meeting["id"],
                                        "participant": {"display_name": "나"}}).status_code == 403
    assert reader.call("set_meeting_availability", {"meeting_id": meeting["id"], "participant_id": me["id"],
                                                    "time_slots": []}).status_code == 403
