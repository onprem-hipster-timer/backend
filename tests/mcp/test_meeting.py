"""MCP 미팅 도구 (app/mcp/meeting/)

- 도구의 결과는 같은 사용자가 REST로 받는 응답을 도구의 결과 모양으로 줄인 것이다
- daily는 start_time·end_time을 00:00으로, weekly는 그에 더해 end_date를 start_date + 6일로 채운다
- 방식이 채우는 필드를 함께 주면 422다. hourly는 채우지 않고, 그 밖의 검증은 REST가 한다
"""
from app.mcp.common.dto import PageArgs
from app.mcp.common.page import page
from app.mcp.common.service import compact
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
    assert listed == page(rest.get("/v1/meetings", timezone="Asia/Seoul"), PageArgs())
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
