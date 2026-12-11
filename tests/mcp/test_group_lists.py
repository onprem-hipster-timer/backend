"""MCP 태그 그룹·할 일 그룹 목록 도구 (app/mcp/tag/tools.py, app/mcp/todo/tools.py)

- 목록은 같은 사용자가 REST로 받는 목록과 같고, limit·offset으로 나눠 준다
- 태그 그룹은 그 그룹의 태그를 담는다. 다른 사람의 그룹은 나오지 않는다
- 받은 태그 id·할 일 그룹 id로 할 일 목록을 거를 수 있다
"""
import pytest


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
    assert page["items"] == rest.get("/v1/tags/groups")
    assert page["total"] == 2
    assert {tag["name"] for group in page["items"] for tag in group["tags"]} == {"달리기", "수영"}


def test_태그_그룹_목록은_limit만큼_나눠_준다(mcp, rest):
    for name in ("가", "나", "다"):
        _tag_group(rest, name)

    first = mcp.ok("list_tag_groups", {"limit": 2})
    rest_of = mcp.ok("list_tag_groups", {"limit": 2, "offset": first["next_offset"]})
    assert (first["total"], first["next_offset"], len(first["items"])) == (3, 2, 2)
    assert (len(rest_of["items"]), rest_of["next_offset"]) == (1, None)
    assert first["items"] + rest_of["items"] == rest.get("/v1/tags/groups")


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

    page = mcp.ok("list_todo_groups")
    assert page["items"] == rest.get("/v1/todos/groups")
    assert [group["is_default"] for group in page["items"]] == [True, False]


def test_할_일_그룹_목록의_id로_할_일을_거른다(mcp, rest):
    group = rest.post("/v1/todos/groups", {"name": "업무", "color": "#FF5733"})
    in_group = mcp.ok("create_todo", {"todo": {"title": "보고서", "todo_group_id": group["id"]}})
    mcp.ok("create_todo", {"todo": {"title": "장보기"}})

    ids = [item["id"] for item in mcp.ok("list_todo_groups")["items"] if not item["is_default"]]
    assert [todo["id"] for todo in mcp.ok("list_todos", {"todo_group_ids": ids})["items"]] == [in_group["id"]]
