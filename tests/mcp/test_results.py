"""MCP 도구의 결과 모양 (app/mcp/common/service.py, app/mcp/todo/service.py, app/mcp/schedule/service.py)

- 값이 null인 키는 안쪽 객체까지 빠진다. 목록의 겉(items, total, next_offset)은 그대로다
- 자기 것에는 owner_id·is_shared가 없고, 다른 사람이 공유한 것에는 있다. visibility_level은 값이 있으면 남는다
- 할 일에 딸린 일정은 id, start_time, end_time만 담는다
- 목록 도구의 항목에는 created_at이 없고, 조회 도구에는 있다
- REST 응답은 그대로다
"""
import pytest

from app.mcp.common.dto import PageArgs
from app.mcp.common.page import page
from app.mcp.common.service import compact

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


def test_목록의_겉은_마지막_부분의_null인_next_offset도_남긴다():
    result = page([{"id": 1, "memo": None}], PageArgs())
    assert result == {"items": [{"id": 1}], "total": 1, "next_offset": None}


# ============ 도구 결과 ============

@pytest.fixture
def todo(mcp):
    return mcp.ok("create_todo", {"todo": {"title": "보고서", "deadline": DEADLINE}})


def test_할_일_조회는_null인_키와_자기_것의_주인_표시가_없고_created_at은_있다(mcp, todo):
    got = mcp.ok("get_todo", {"todo_id": todo["id"]})
    assert None not in got.values()
    assert {"description", "parent_id", "visibility_level", "owner_id", "is_shared"}.isdisjoint(got)
    assert "created_at" in got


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


def test_목록의_항목에는_created_at이_없다(mcp, todo):
    mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": DEADLINE, "end_time": "2024-02-01T10:00:00Z"}})
    [listed_todo] = mcp.ok("list_todos")["items"]
    schedules = mcp.ok("list_schedules", RANGE)["items"]
    assert "created_at" not in listed_todo
    assert schedules and all("created_at" not in item for item in schedules)
    assert "created_at" in mcp.ok("get_schedule", {"schedule_id": schedules[0]["id"]})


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
