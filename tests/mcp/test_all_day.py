"""MCP 일정 도구의 종일 일정 (app/mcp/schedule/dto.py AllDayInput, service.py)

- 본문의 all_day 날짜로 시작은 그날 00:00, 종료는 마지막 날 23:59를 timezone 인자의 시각으로 채운다
- timezone이 없거나 시각을 함께 주거나 종료일이 시작일보다 빠르면 422, 틀린 timezone은 REST와 같은 400이다.
  어느 경우든 일정을 만들거나 바꾸지 않는다
"""
from tests.mcp.test_tools import END, RANGE, START, rest  # noqa: F401 (rest는 픽스처)

DECEMBER = {"start_date": "2026-12-01T00:00:00Z", "end_date": "2027-01-01T00:00:00Z"}


def _arguments(all_day: dict, timezone: str | None = "Asia/Seoul", **fields) -> dict:
    arguments = {"schedule": {"title": "휴가", "all_day": all_day, **fields}}
    if timezone is not None:
        arguments["timezone"] = timezone
    return arguments


def test_하루를_주면_그날_0시부터_23시_59분까지인_일정이_된다(mcp):
    created = mcp.ok("create_schedule", _arguments({"start_date": "2026-12-25"}))
    assert (created["start_time"], created["end_time"]) == ("2026-12-25T00:00:00+0900", "2026-12-25T23:59:00+0900")


def test_여러_날을_주면_첫날_0시부터_마지막_날_23시_59분까지다(mcp):
    created = mcp.ok("create_schedule", _arguments({"start_date": "2026-12-01", "end_date": "2026-12-07"}, "+09:00"))
    assert (created["start_time"], created["end_time"]) == ("2026-12-01T00:00:00+0900", "2026-12-07T23:59:00+0900")


def test_서머타임이_있는_지역은_그날의_시차로_채운다(mcp):
    created = mcp.ok("create_schedule", _arguments({"start_date": "2026-07-04"}, "America/New_York"))
    assert (created["start_time"], created["end_time"]) == ("2026-07-04T00:00:00-0400", "2026-07-04T23:59:00-0400")


def test_UTC로_보면_저장된_시각은_시차만큼_앞선다(mcp):
    created = mcp.ok("create_schedule", _arguments({"start_date": "2026-12-25"}))
    got = mcp.ok("get_schedule", {"schedule_id": created["id"]})
    assert (got["start_time"], got["end_time"]) == ("2026-12-24T15:00:00+0000", "2026-12-25T14:59:00+0000")


def test_시각이_있던_일정을_종일로_바꾼다(mcp):
    created = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END}})
    changed = mcp.ok("update_schedule", {
        "schedule_id": created["id"], "changes": {"title": "쉬는 날", "all_day": {"start_date": "2024-01-01"}},
        "timezone": "Asia/Seoul",
    })
    assert (changed["title"], changed["start_time"], changed["end_time"]) == (
        "쉬는 날", "2024-01-01T00:00:00+0900", "2024-01-01T23:59:00+0900",
    )


def test_반복_일정의_한_회차만_종일로_바꾼다(mcp):
    series = mcp.ok("create_schedule", {
        "schedule": {"title": "주간", "start_time": START, "end_time": END, "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO"},
    })
    second = mcp.ok("list_schedules", RANGE)["items"][1]
    changed = mcp.ok("update_schedule", {
        "schedule_id": series["id"], "instance_start": second["instance_start"],
        "changes": {"all_day": {"start_date": "2024-01-08"}}, "timezone": "UTC",
    })
    assert (changed["start_time"], changed["end_time"]) == ("2024-01-08T00:00:00+0000", "2024-01-08T23:59:00+0000")
    others = [item for item in mcp.ok("list_schedules", RANGE)["items"] if item["start_time"] != changed["start_time"]]
    assert all(item["start_time"].endswith("T10:00:00+0000") for item in others)


def test_all_day_없이_바꾸면_시각을_건드리지_않는다(mcp):
    created = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END}})
    changed = mcp.ok("update_schedule", {"schedule_id": created["id"], "changes": {"title": "바뀐 회의"}})
    assert (changed["start_time"], changed["end_time"]) == ("2024-01-01T10:00:00+0000", "2024-01-01T12:00:00+0000")


def test_시간대가_없으면_만들지_않는다(mcp):
    error = mcp.error("create_schedule", _arguments({"start_date": "2026-12-25"}, timezone=None))
    assert error["status_code"] == 422
    assert [(item["loc"], item["msg"]) for item in error["detail"]] == [
        (["schedule"], "Value error, timezone is required with all_day"),
    ]
    assert mcp.ok("list_schedules", DECEMBER)["items"] == []


def test_틀린_시간대는_REST의_시간대_오류와_같다(mcp, rest):
    error = mcp.error("create_schedule", _arguments({"start_date": "2026-12-25"}, "Mars/Olympus"))
    r = rest.post("/v1/schedules", {"title": "휴가", "start_time": START, "end_time": END}, timezone="Mars/Olympus")
    assert error == {"status_code": r.status_code, "detail": r.json()["message"]}
    assert error["status_code"] == 400


def test_시각을_함께_주면_만들지_않는다(mcp):
    error = mcp.error("create_schedule", _arguments({"start_date": "2026-12-25"}, start_time=START))
    assert [(item["loc"], item["msg"]) for item in error["detail"]] == [
        (["schedule"], "Value error, give either all_day or start_time and end_time"),
    ]
    assert mcp.ok("list_schedules", DECEMBER)["items"] == []


def test_바꿀_때도_시각을_함께_주면_바꾸지_않는다(mcp):
    created = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END}})
    error = mcp.error("update_schedule", {
        "schedule_id": created["id"], "changes": {"end_time": END, "all_day": {"start_date": "2024-01-01"}},
        "timezone": "Asia/Seoul",
    })
    assert error["status_code"] == 422
    assert mcp.ok("get_schedule", {"schedule_id": created["id"]})["start_time"] == "2024-01-01T10:00:00+0000"


def test_종료일이_시작일보다_빠르면_만들지_않는다(mcp):
    error = mcp.error("create_schedule", _arguments({"start_date": "2026-12-25", "end_date": "2026-12-24"}))
    assert error["status_code"] == 422
    assert error["detail"][0]["loc"] == ["schedule", "all_day", "end_date"]


def test_날짜가_아니면_422다(mcp):
    error = mcp.error("create_schedule", _arguments({"start_date": "12월 25일"}))
    assert error["status_code"] == 422
    assert error["detail"][0]["loc"] == ["schedule", "all_day", "start_date"]


def test_all_day에_모르는_키가_있으면_422다(mcp):
    error = mcp.error("create_schedule", _arguments({"start_date": "2026-12-25", "hours": 3}))
    assert error["status_code"] == 422
    assert error["detail"][0]["loc"] == ["schedule", "all_day", "hours"]


def test_all_day도_시각도_없으면_REST가_필수_시각을_요구한다(mcp):
    error = mcp.error("create_schedule", {"schedule": {"title": "휴가"}})
    assert error["status_code"] == 422
    assert {item["loc"][-1] for item in error["detail"]} == {"start_time", "end_time"}


def test_all_day가_null이면_없는_것과_같다(mcp):
    created = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END,
                                                      "all_day": None}})
    assert created["start_time"] == "2024-01-01T10:00:00+0000"


def test_도구_정의에서_all_day는_본문에_있고_시각은_필수가_아니다(mcp):
    tools = {tool["name"]: tool for tool in mcp.post("tools/list").json()["result"]["tools"]}
    schedule = tools["create_schedule"]["inputSchema"]["properties"]["schedule"]
    assert "all_day" in schedule["properties"]
    assert schedule["required"] == ["title"]
    assert "all_day" not in tools["create_schedule"]["inputSchema"]["properties"]
    assert "all_day" in tools["update_schedule"]["inputSchema"]["properties"]["changes"]["properties"]
