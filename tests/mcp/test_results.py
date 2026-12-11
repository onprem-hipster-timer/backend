"""MCP 도구의 결과 모양 (app/mcp/common/tool.py BoundTool.output, app/mcp/common/service.py, app/mcp/todo/service.py)

- 값이 null인 키는 안쪽 객체까지 빠진다. 목록의 겉(items, total, next_offset)은 그대로다
- 자기 것에는 owner_id·is_shared가 없고, 다른 사람이 공유한 것에는 있다. visibility_level은 값이 있으면 남는다
- 할 일에 딸린 일정은 id, start_time, end_time만 담는다
- created_at·updated_at은 모든 도구의 결과에서 안쪽 객체까지 빠진다. 읽기 도구의 full: true면 남는다
- 조회·목록 도구에 full: true를 주면 REST 응답 그대로다(목록은 겉 안의 항목). 쓰기 도구는 full을 받지 않는다
- REST 응답은 그대로다
"""
import pytest

from app.mcp.common.service import compact
from tests.mcp.conftest import LEGACY, READ, Mcp, mcp_token

DEADLINE = "2024-02-01T09:00:00Z"
RANGE = {"start_date": "2024-01-01T00:00:00Z", "end_date": "2024-03-01T00:00:00Z"}


# ============ compact ============

def test_null인_키는_안쪽_객체와_목록_안의_객체에서도_빠진다():
    value = {"a": None, "b": {"c": None, "d": 1}, "e": [{"f": None, "g": 2}], "h": {"i": None}}
    assert compact(value) == {"b": {"d": 1}, "e": [{"g": 2}], "h": {}}


def test_false와_0과_빈_값은_null이_아니라_남는다():
    value = {"done": False, "count": 0, "text": "", "items": [], "tags": {}}
    assert compact(value) == value


def test_자기_것의_owner_id와_is_shared는_빠지고_공유받은_것은_남는다():
    own = {"id": 1, "owner_id": "me", "is_shared": False, "visibility_level": "public"}
    shared = {"id": 2, "owner_id": "you", "is_shared": True, "visibility_level": None}
    assert compact([own, shared]) == [
        {"id": 1, "visibility_level": "public"},
        {"id": 2, "owner_id": "you", "is_shared": True},
    ]


def test_is_shared가_없는_객체의_owner_id는_남는다():
    assert compact({"owner_id": "me"}) == {"owner_id": "me"}


def test_목록의_겉은_마지막_부분의_null인_next_offset도_남긴다(mcp):
    mcp.ok("create_todo", {"todo": {"title": "하나"}})
    result = mcp.ok("list_todos")
    assert (result["total"], result["next_offset"]) == (1, None)
    assert "description" not in result["items"][0]


# ============ 도구 결과 ============

@pytest.fixture
def todo(mcp):
    return mcp.ok("create_todo", {"todo": {"title": "보고서", "deadline": DEADLINE}})


def test_할_일_조회는_null인_키와_자기_것의_주인_표시와_created_at이_없다(mcp, todo):
    got = mcp.ok("get_todo", {"todo_id": todo["id"]})
    assert None not in got.values()
    assert {"description", "parent_id", "visibility_level", "owner_id", "is_shared", "created_at"}.isdisjoint(got)


def test_할_일에_딸린_일정은_id와_시작_끝_시각만_담는다(mcp, todo):
    for result in (todo, mcp.ok("get_todo", {"todo_id": todo["id"]}), mcp.ok("list_todos")["items"][0]):
        [schedule] = result["schedules"]
        assert set(schedule) == {"id", "start_time", "end_time"}
        assert schedule["start_time"] == "2024-02-01T09:00:00+0000"


def test_할_일을_바꾼_결과도_같은_모양이다(mcp, todo):
    changed = mcp.ok("update_todo", {"todo_id": todo["id"], "changes": {"description": "설명"}})
    assert changed["description"] == "설명"
    assert set(changed["schedules"][0]) == {"id", "start_time", "end_time"}
    assert "owner_id" not in changed


def test_마감이_없는_할_일은_빈_일정_목록을_담는다(mcp):
    created = mcp.ok("create_todo", {"todo": {"title": "마감 없음"}})
    assert created["schedules"] == []
    assert "deadline" not in created


def _keys(value) -> set:
    """value 안의 모든 객체의 키"""
    if isinstance(value, list):
        return set().union(*map(_keys, value)) if value else set()
    if isinstance(value, dict):
        return set(value).union(*map(_keys, value.values()))
    return set()


def _tag(client, tokens) -> dict:
    headers = tokens.member("member-1")
    group = client.post("/v1/tags/groups", json={"name": "운동", "color": "#FF5733"}, headers=headers).json()
    r = client.post("/v1/tags", json={"name": "달리기", "color": "#00FF00", "group_id": group["id"]}, headers=headers)
    return r.json()


def test_모든_도구의_결과에는_안쪽까지_created_at과_updated_at이_없다(mcp, client, tokens, todo):
    schedule = {"title": "회의", "start_time": DEADLINE, "end_time": "2024-02-01T10:00:00Z"}
    created = mcp.ok("create_schedule", {"schedule": schedule})
    changed = mcp.ok("update_schedule", {"schedule_id": created["id"], "changes": {"title": "바뀐 회의"}})
    meeting = mcp.ok("create_meeting", {"meeting": {
        "title": "회식", "start_date": "2024-01-08", "end_date": "2024-01-12", "timezone": "Asia/Seoul", "mode": "daily",
    }})
    tag = _tag(client, tokens)
    mcp.ok("update_todo", {"todo_id": todo["id"], "changes": {"tag_ids": [tag["id"]]}})

    results = [
        todo, created, changed, meeting,
        mcp.ok("get_todo", {"todo_id": todo["id"]}),
        mcp.ok("update_todo", {"todo_id": todo["id"], "changes": {"title": "새 제목"}}),
        mcp.ok("get_schedule", {"schedule_id": created["id"]}),
        mcp.ok("get_meeting", {"meeting_id": meeting["id"]}),
        mcp.ok("list_todos"), mcp.ok("list_schedules", RANGE), mcp.ok("list_meetings"),
        mcp.ok("list_tag_groups"), mcp.ok("list_todo_groups"),
    ]
    assert mcp.ok("get_todo", {"todo_id": todo["id"]})["tags"][0]["name"] == "달리기"
    assert mcp.ok("list_tag_groups")["items"][0]["tags"][0]["name"] == "달리기"
    assert mcp.ok("list_todo_groups")["items"]
    for result in results:
        assert {"created_at", "updated_at"}.isdisjoint(_keys(result)), result


def test_full이면_조회와_목록과_안쪽_객체에_created_at과_updated_at이_있다(mcp, client, tokens, todo):
    _tag(client, tokens)
    meeting = mcp.ok("create_meeting", {"meeting": {
        "title": "회식", "start_date": "2024-01-08", "end_date": "2024-01-12", "timezone": "Asia/Seoul", "mode": "daily",
    }})
    tag_group = mcp.ok("list_tag_groups", {"full": True})["items"][0]
    assert "created_at" in mcp.ok("get_todo", {"todo_id": todo["id"], "full": True})
    assert "created_at" in mcp.ok("list_todos", {"full": True})["items"][0]
    assert {"created_at", "updated_at"} <= set(mcp.ok("get_meeting", {"meeting_id": meeting["id"], "full": True}))
    assert {"created_at", "updated_at"} <= set(mcp.ok("list_meetings", {"full": True})["items"][0])
    assert {"created_at", "updated_at"} <= set(tag_group) and {"created_at", "updated_at"} <= set(tag_group["tags"][0])
    assert {"created_at", "updated_at"} <= set(mcp.ok("list_todo_groups", {"full": True})["items"][0])


def test_빈_목록은_겉만_있다(mcp):
    assert mcp.ok("list_todos") == {"items": [], "total": 0, "next_offset": None}
    assert mcp.ok("list_schedules", RANGE) == {"items": [], "total": 0, "next_offset": None}


def test_공유받은_할_일에는_주인과_공유_표시와_공개_범위가_있다(mcp, other, client, tokens):
    shared = other.ok("create_todo", {"todo": {"title": "같이 볼 일"}})
    r = client.put(f"/v1/visibility/todo/{shared['id']}", json={"level": "public"}, headers=tokens.member("member-2"))
    assert r.status_code == 200, r.text
    mcp.ok("create_todo", {"todo": {"title": "내 일"}})

    items = {item["title"]: item for item in mcp.ok("list_todos", {"scope": "all"})["items"]}
    assert (items["같이 볼 일"]["owner_id"], items["같이 볼 일"]["is_shared"]) == ("member-2", True)
    assert items["같이 볼 일"]["visibility_level"] == "public"
    assert {"owner_id", "is_shared"}.isdisjoint(items["내 일"])


def test_공개_범위를_정한_자기_할_일은_공개_범위만_남는다(mcp, client, tokens, todo):
    r = client.put(f"/v1/visibility/todo/{todo['id']}", json={"level": "friends"}, headers=tokens.member("member-1"))
    assert r.status_code == 200, r.text
    got = mcp.ok("get_todo", {"todo_id": todo["id"]})
    assert got["visibility_level"] == "friends"
    assert {"owner_id", "is_shared"}.isdisjoint(got)


def test_REST의_응답은_줄이지_않는다(mcp, client, tokens, todo):
    rest = client.get(f"/v1/todos/{todo['id']}", headers=tokens.member("member-1")).json()
    assert (rest["owner_id"], rest["is_shared"], rest["description"]) == ("member-1", False, None)
    assert {"title", "created_at", "state"} <= set(rest["schedules"][0])
    listed = client.get("/v1/todos", headers=tokens.member("member-1")).json()
    assert "created_at" in listed[0]


# ============ full ============

def _rest(client, tokens, path, **params):
    r = client.get(path, params=params, headers=tokens.member("member-1"))
    assert r.status_code == 200, r.text
    return r.json()


def test_조회에_full을_주면_REST의_응답_그대로다(mcp, client, tokens, todo):
    schedule_id = todo["schedules"][0]["id"]
    assert mcp.ok("get_todo", {"todo_id": todo["id"], "full": True}) == _rest(client, tokens, f"/v1/todos/{todo['id']}")
    assert mcp.ok("get_schedule", {"schedule_id": schedule_id, "full": True}) == _rest(
        client, tokens, f"/v1/schedules/{schedule_id}",
    )


def test_목록에_full을_주면_항목이_REST의_목록_그대로이고_겉은_같다(mcp, client, tokens, todo):
    todos = mcp.ok("list_todos", {"full": True})
    schedules = mcp.ok("list_schedules", {**RANGE, "full": True})
    assert todos == {"items": _rest(client, tokens, "/v1/todos"), "total": 1, "next_offset": None}
    assert schedules["items"] == _rest(client, tokens, "/v1/schedules", **RANGE)
    assert "created_at" in todos["items"][0] and "title" in todos["items"][0]["schedules"][0]


def test_full을_주지_않거나_false면_줄인_결과다(mcp, todo):
    for arguments in ({}, {"full": False}):
        got = mcp.ok("get_todo", {"todo_id": todo["id"], **arguments})
        listed = mcp.ok("list_todos", arguments)["items"][0]
        assert {"owner_id", "is_shared", "description"}.isdisjoint(got)
        assert set(got["schedules"][0]) == {"id", "start_time", "end_time"}
        assert "created_at" not in listed


def test_full로_받은_목록도_limit와_offset으로_나눠_받는다(mcp, client, tokens):
    for title in ("가", "나", "다"):
        mcp.ok("create_todo", {"todo": {"title": title}})
    everything = _rest(client, tokens, "/v1/todos")

    first = mcp.ok("list_todos", {"full": True, "limit": 2})
    second = mcp.ok("list_todos", {"full": True, "limit": 2, "offset": first["next_offset"]})
    assert (first["items"], first["total"], first["next_offset"]) == (everything[:2], 3, 2)
    assert (second["items"], second["next_offset"]) == (everything[2:], None)


def test_full로_받은_목록에는_자기_것과_공유받은_것_모두_주인_표시가_있다(mcp, other, client, tokens):
    shared = other.ok("create_todo", {"todo": {"title": "같이 볼 일"}})
    r = client.put(f"/v1/visibility/todo/{shared['id']}", json={"level": "public"}, headers=tokens.member("member-2"))
    assert r.status_code == 200, r.text
    mcp.ok("create_todo", {"todo": {"title": "내 일"}})

    items = {item["title"]: item for item in mcp.ok("list_todos", {"scope": "all", "full": True})["items"]}
    assert (items["내 일"]["owner_id"], items["내 일"]["is_shared"]) == ("member-1", False)
    assert (items["같이 볼 일"]["owner_id"], items["같이 볼 일"]["is_shared"]) == ("member-2", True)
    assert list(items.values()) == _rest(client, tokens, "/v1/todos", scope="all")


def test_미팅과_그룹_목록도_full이면_REST의_응답_그대로다(mcp, client, tokens):
    meeting = mcp.ok("create_meeting", {"meeting": {
        "title": "회식", "start_date": "2024-01-08", "end_date": "2024-01-12", "timezone": "Asia/Seoul", "mode": "daily",
    }})
    assert mcp.ok("get_meeting", {"meeting_id": meeting["id"], "full": True}) == _rest(
        client, tokens, f"/v1/meetings/{meeting['id']}",
    )
    assert mcp.ok("list_meetings", {"full": True})["items"] == _rest(client, tokens, "/v1/meetings")
    assert mcp.ok("list_tag_groups", {"full": True})["items"] == _rest(client, tokens, "/v1/tags/groups")


WRITE_TOOLS = [
    "create_schedule", "update_schedule", "delete_schedule", "create_todo", "update_todo", "delete_todo",
    "create_meeting", "update_meeting", "delete_meeting",
]


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_쓰기_도구에_full을_주면_모르는_인자로_거절한다(mcp, name):
    error = mcp.error(name, {"full": True})
    assert error["status_code"] == 422
    assert {"type": "extra_forbidden", "loc": ["full"], "msg": "Extra inputs are not permitted"} in error["detail"]


@pytest.mark.parametrize("value", ["true", 1, None, []])
def test_full이_참거짓이_아니면_422다(mcp, todo, value):
    for name, arguments in (("get_todo", {"todo_id": todo["id"]}), ("list_todos", {})):
        error = mcp.error(name, {**arguments, "full": value})
        assert error["status_code"] == 422
        assert [item["loc"] for item in error["detail"]] == [["full"]]


# ============ 클라이언트에 알리는 문구 ============

def test_서버_안내는_결과에서_빠지는_키와_full을_알린다(client, tokens):
    instructions = Mcp(client, mcp_token(tokens, READ), LEGACY).initialize().json()["result"]["instructions"]
    for word in ("created_at", "updated_at", "owner_id", "is_shared", "full: true", "created or last changed"):
        assert word in instructions


def test_도구_정의는_full이_되살리는_키와_할_일_일정의_모양을_알린다(mcp):
    tools = {tool["name"]: tool for tool in mcp.post("tools/list").json()["result"]["tools"]}
    full = tools["get_meeting"]["inputSchema"]["properties"]["full"]["description"]
    assert "created_at" in full and "updated_at" in full and "created or last changed" in full
    for name in ("get_todo", "list_todos"):
        assert "only id, start_time and end_time unless full is true" in tools[name]["description"]
