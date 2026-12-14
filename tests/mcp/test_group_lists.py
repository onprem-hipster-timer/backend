"""MCP 태그 그룹·할 일 그룹 목록 도구 (app/mcp/tag/tools.py, app/mcp/todo/tools.py)

- 목록은 같은 사용자가 REST로 받는 목록을 도구의 결과 모양으로 줄인 것이고, limit·offset으로 나눠 준다
- 태그 그룹은 그 그룹의 태그를 담는다. 다른 사람의 그룹은 나오지 않는다
- 받은 태그 id·할 일 그룹 id로 할 일 목록을 거를 수 있다
- 할 일 그룹 목록 도구는 기본 그룹을 만들지 않는다. REST 목록과 할 일 만들기는 지금처럼 기본 그룹을 만든다
- 할 일 그룹 만들기 도구로 만든 그룹은 REST 목록에 나오고, 그 id로 할 일을 만들고 옮길 수 있다
"""
import pytest
from sqlmodel import Session, select

from app.models.todo_group import TodoGroup

from app.mcp.common.result import compact


@pytest.fixture
def rest(client, tokens):
    """같은 사용자(member-1)의 앱 토큰으로 REST를 부른다"""
    headers = tokens.member("member-1")

    class Rest:
        def get(self, path, **params):
            r = client.get(path, params=params, headers=headers)
            assert r.status_code == 200, r.text
            return r.json()

        def post(self, path, body):
            r = client.post(path, json=body, headers=headers)
            assert r.status_code == 201, r.text
            return r.json()

    return Rest()


def _tag_group(rest, name: str, *tags: str) -> dict:
    group = rest.post("/v1/tags/groups", {"name": name, "color": "#FF5733"})
    group["tags"] = [rest.post("/v1/tags", {"name": tag, "color": "#00FF00", "group_id": group["id"]}) for tag in tags]
    return group


# ============ 태그 그룹 ============

def test_태그_그룹이_없으면_빈_목록이다(mcp):
    assert mcp.ok("list_tag_groups") == {"items": [], "total": 0, "next_offset": None}


def test_태그_그룹_목록은_태그를_담고_REST의_목록과_같다(mcp, rest):
    _tag_group(rest, "운동", "달리기", "수영")
    _tag_group(rest, "공부")

    page = mcp.ok("list_tag_groups")
    assert page["items"] == compact(rest.get("/v1/tags/groups"))
    assert page["total"] == 2
    assert {tag["name"] for group in page["items"] for tag in group["tags"]} == {"달리기", "수영"}


def test_태그_그룹_목록은_limit만큼_나눠_준다(mcp, rest):
    for name in ("가", "나", "다"):
        _tag_group(rest, name)

    first = mcp.ok("list_tag_groups", {"limit": 2})
    rest_of = mcp.ok("list_tag_groups", {"limit": 2, "offset": first["next_offset"]})
    assert (first["total"], first["next_offset"], len(first["items"])) == (3, 2, 2)
    assert (len(rest_of["items"]), rest_of["next_offset"]) == (1, None)
    assert first["items"] + rest_of["items"] == compact(rest.get("/v1/tags/groups"))


def test_다른_사람의_태그_그룹은_나오지_않는다(mcp, other, rest):
    _tag_group(rest, "운동", "달리기")
    assert other.ok("list_tag_groups")["items"] == []


def test_태그_그룹_목록의_태그_id로_할_일을_거른다(mcp, rest):
    group = _tag_group(rest, "운동", "달리기")
    tag_id = mcp.ok("list_tag_groups")["items"][0]["tags"][0]["id"]
    assert tag_id == group["tags"][0]["id"]
    tagged = mcp.ok("create_todo", {"todo": {"title": "달리기", "tag_ids": [tag_id]}})
    mcp.ok("create_todo", {"todo": {"title": "태그 없음"}})

    assert [todo["id"] for todo in mcp.ok("list_todos", {"tag_ids": [tag_id]})["items"]] == [tagged["id"]]


# ============ 할 일 그룹 ============

def test_할_일_그룹_목록은_기본_그룹이_먼저이고_REST의_목록과_같다(mcp, rest):
    rest.post("/v1/todos/groups", {"name": "가나다", "color": "#FF5733"})
    mcp.ok("create_todo", {"todo": {"title": "기본 그룹에 들어갈 일"}})

    page = mcp.ok("list_todo_groups")
    assert page["items"] == compact(rest.get("/v1/todos/groups"))
    assert [group["is_default"] for group in page["items"]] == [True, False]


def test_할_일_그룹_목록의_id로_할_일을_거른다(mcp, rest):
    group = rest.post("/v1/todos/groups", {"name": "업무", "color": "#FF5733"})
    in_group = mcp.ok("create_todo", {"todo": {"title": "보고서", "todo_group_id": group["id"]}})
    mcp.ok("create_todo", {"todo": {"title": "장보기"}})

    ids = [item["id"] for item in mcp.ok("list_todo_groups")["items"] if not item["is_default"]]
    assert [todo["id"] for todo in mcp.ok("list_todos", {"todo_group_ids": ids})["items"]] == [in_group["id"]]


def _todo_groups(db) -> list[TodoGroup]:
    with Session(db) as session:
        return list(session.exec(select(TodoGroup)).all())


def test_그룹이_없는_사용자가_할_일_그룹_목록을_받으면_빈_목록이고_그룹이_생기지_않는다(mcp, db):
    assert mcp.ok("list_todo_groups") == {"items": [], "total": 0, "next_offset": None}
    assert _todo_groups(db) == []


def test_그룹이_없는_사용자도_REST_목록에서는_기본_그룹을_받는다(mcp, rest, db):
    mcp.ok("list_todo_groups")
    groups = rest.get("/v1/todos/groups")
    assert [(group["name"], group["is_default"]) for group in groups] == [("기본", True)]
    assert mcp.ok("list_todo_groups")["items"] == compact(groups)


def test_그룹이_없는_사용자가_목록을_받은_뒤_그룹_없이_할_일을_만들면_기본_그룹에_들어간다(mcp, db):
    mcp.ok("list_todo_groups")
    todo = mcp.ok("create_todo", {"todo": {"title": "첫 할 일"}})
    [group] = mcp.ok("list_todo_groups")["items"]
    assert group["is_default"] is True
    assert todo["todo_group_id"] == group["id"]
    assert [str(row.id) for row in _todo_groups(db)] == [group["id"]]


# ============ 할 일 그룹 만들기 ============

def test_만든_할_일_그룹은_REST_목록에_나온다(mcp, rest):
    group = mcp.ok("create_todo_group", {"group": {"name": "업무", "color": "#FF5733", "description": "회사 일"}})

    assert group["name"] == "업무"
    assert [item for item in compact(rest.get("/v1/todos/groups")) if item["id"] == group["id"]] == [group]


def test_만든_할_일_그룹의_id로_할_일을_만들고_옮긴다(mcp):
    group = mcp.ok("create_todo_group", {"group": {"name": "업무", "color": "#FF5733"}})
    created = mcp.ok("create_todo", {"todo": {"title": "보고서", "todo_group_id": group["id"]}})
    moved = mcp.ok("create_todo", {"todo": {"title": "장보기"}})
    moved = mcp.ok("update_todo", {"todo_id": moved["id"], "changes": {"todo_group_id": group["id"]}})

    assert created["todo_group_id"] == moved["todo_group_id"] == group["id"]
    assert sorted(t["title"] for t in mcp.ok("list_todos", {"todo_group_ids": [group["id"]]})["items"]) == ["보고서", "장보기"]


@pytest.mark.parametrize("group", [{"name": "업무", "color": "빨강"}, {"color": "#FF5733"}, {"name": "업무"}])
def test_색이_hex가_아니거나_이름이나_색이_없으면_422이고_그룹이_생기지_않는다(mcp, db, group):
    assert mcp.error("create_todo_group", {"group": group})["status_code"] == 422
    assert _todo_groups(db) == []
