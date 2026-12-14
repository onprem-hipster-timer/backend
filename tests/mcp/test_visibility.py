"""MCP 공개 범위 도구 (app/mcp/visibility/tools.py)

- get_visibility는 GET /v1/visibility/{resource_type}/{resource_id}를 부르는 읽기 도구다. 읽기 scope만 있으면 되고,
  결과는 REST 응답을 줄인 것이다. 공개 범위를 정한 적 없는 내 항목은 없는 것과 같은 오류다
- set_visibility는 PATCH /v1/visibility/{resource_type}/{resource_id}를 부른다. 결과는 REST 응답을 도구의 결과 모양으로 줄인 것이다
- 준 필드만 바뀐다. 이미 공유한 대상은 빼지 않으면 남는다
- 미팅을 public으로 바꾸면 allow_guests를 켤 수 있고 다른 회원이 볼 수 있다. private으로 되돌리면 다시 없는 것과 같다
- 다른 회원의 것, 없는 것, 공유받은 것, 종류가 다른 것은 모두 같은 오류이고 아무것도 바뀌지 않는다
- resource_type은 schedule, todo, meeting 중 하나 그대로, resource_id는 UUID만 받는다. 그 밖의 값(timer 포함)은
  REST 요청 없이 422(loc ["path", 이름])다
- 본문 검증은 REST가 한다
"""
import json

import pytest

from app.domain.meeting.service import ALLOW_GUESTS_REQUIRES_PUBLIC
from app.mcp.common.result import compact
from tests.mcp.conftest import (
    END, MEETING, MISSING, RANGE, READ, START, VISIBILITY, WRITE, Mcp, mcp_token, openapi_with,
)


def _set(client: Mcp, resource_type: str, resource_id: str, level: str, **fields) -> dict:
    return client.ok("set_visibility", {
        "resource_type": resource_type, "resource_id": resource_id, "changes": {"level": level, **fields},
    })


def _stored(rest, resource_type: str, resource_id: str) -> tuple:
    """주인이 REST로 보는 공개 범위 (상태 코드와 본문)"""
    r = rest.get_response(f"/v1/visibility/{resource_type}/{resource_id}")
    return r.status_code, {k: v for k, v in r.json().items() if k not in ("error_id", "timestamp")}


# ============ 읽기 ============

def test_읽기_scope만_있는_토큰으로_공개_범위를_읽으면_REST_응답을_줄인_것이다(mcp, reader, items, rest):
    _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["a@example.com"], add_domains=["example.org"])

    result = reader.ok("get_visibility", {"resource_type": "todo", "resource_id": items["todo"]})

    assert result == compact(_stored(rest, "todo", items["todo"])[1])
    assert (result["level"], result["allowed_emails"], result["allowed_domains"]) == (
        "allowed_emails", ["a@example.com"], ["example.org"],
    )
    assert "created_at" not in result
    full = reader.ok("get_visibility", {"resource_type": "todo", "resource_id": items["todo"], "full": True})
    assert full == _stored(rest, "todo", items["todo"])[1]


def test_공개_범위를_정한_적_없는_내_항목을_읽으면_없는_것과_같은_오류다(reader, items, rest):
    assert _stored(rest, "meeting", items["meeting"])[0] == 404

    error = reader.error("get_visibility", {"resource_type": "meeting", "resource_id": items["meeting"]})

    assert error == reader.error("get_visibility", {"resource_type": "meeting", "resource_id": MISSING})
    assert error["status_code"] == 404


def test_다른_회원의_공개_범위를_읽으면_없는_것과_같은_오류다(mcp, other, items):
    _set(mcp, "todo", items["todo"], "public")
    assert other.ok("get_todo", {"todo_id": items["todo"]})["is_shared"] is True

    def attempt(resource_id):
        return other.error("get_visibility", {"resource_type": "todo", "resource_id": resource_id})

    assert attempt(items["todo"]) == attempt(MISSING)
    assert attempt(MISSING)["status_code"] == 404


def test_반복_일정은_parent_id로_공개_범위를_읽는다(mcp, reader):
    series = mcp.ok("create_schedule", {"schedule": {
        "title": "주간", "start_time": START, "end_time": END, "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO",
    }})
    _set(mcp, "schedule", series["id"], "friends")

    assert reader.ok("get_visibility", {"resource_type": "schedule", "resource_id": series["id"]})["level"] == "friends"


def test_게스트의_MCP_토큰으로는_공개_범위를_읽지_못한다(client, tokens, items):
    guest = Mcp(client, mcp_token(tokens, READ, sub="guest-1", schema_id="guest"))
    r = guest.call("get_visibility", {"resource_type": "meeting", "resource_id": items["meeting"]})
    assert r.status_code == 403
    assert r.json() == {"detail": "Guest accounts cannot use this endpoint"}


def test_읽기_쓰기_scope로는_공개_범위를_읽을_수_있지만_바꾸지는_못한다(client, tokens, items, rest):
    writer = Mcp(client, mcp_token(tokens, READ, WRITE))
    rest.put(f"/v1/visibility/todo/{items['todo']}", {"level": "friends"})

    assert writer.ok("get_visibility", {"resource_type": "todo", "resource_id": items["todo"]})["level"] == "friends"
    r = writer.call("set_visibility", {"resource_type": "todo", "resource_id": items["todo"],
                                        "changes": {"level": "public"}})
    assert r.status_code == 403
    assert _stored(rest, "todo", items["todo"])[1]["level"] == "friends"


# ============ 바꾸기 ============

def test_미팅을_공개로_바꾸면_게스트를_켤_수_있고_다른_회원이_본다(mcp, other, items):
    meeting_id = items["meeting"]
    refused = mcp.error("update_meeting", {"meeting_id": meeting_id, "changes": {"allow_guests": True}})
    assert refused == {"status_code": 422, "detail": ALLOW_GUESTS_REQUIRES_PUBLIC}
    missing = other.error("get_meeting", {"meeting_id": MISSING})
    assert other.error("get_meeting", {"meeting_id": meeting_id}) == missing

    assert _set(mcp, "meeting", meeting_id, "public")["level"] == "public"
    changed = mcp.ok("update_meeting", {"meeting_id": meeting_id, "changes": {"allow_guests": True}})
    assert (changed["allow_guests"], changed["visibility_level"]) == (True, "public")
    assert other.ok("get_meeting", {"meeting_id": meeting_id})["title"] == "회식"

    assert _set(mcp, "meeting", meeting_id, "private")["level"] == "private"
    assert other.error("get_meeting", {"meeting_id": meeting_id}) == missing


@pytest.mark.parametrize(
    ("resource_type", "list_tool", "arguments"),
    [("todo", "list_todos", {}), ("schedule", "list_schedules", RANGE)],
)
def test_할_일과_일정을_공개로_바꾸면_다른_회원의_공유_목록에_있고_비공개로_되돌리면_없다(
        mcp, other, items, resource_type, list_tool, arguments,
):
    def shared_ids():
        return [item["id"] for item in other.ok(list_tool, {**arguments, "scope": "shared"})["items"]]

    assert shared_ids() == []
    _set(mcp, resource_type, items[resource_type], "public")
    assert shared_ids() == [items[resource_type]]
    _set(mcp, resource_type, items[resource_type], "private")
    assert shared_ids() == []


def test_반복_일정은_회차의_id로는_없는_것과_같고_parent_id로_바꾸면_모든_회차가_공유된다(mcp, other):
    series = mcp.ok("create_schedule", {"schedule": {
        "title": "주간", "start_time": START, "end_time": END, "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO",
    }})
    occurrences = mcp.ok("list_schedules", RANGE)["items"]
    assert len(occurrences) == 5
    assert {item["parent_id"] for item in occurrences} == {series["id"]}

    def attempt(resource_id):
        return mcp.error("set_visibility", {"resource_type": "schedule", "resource_id": resource_id,
                                            "changes": {"level": "public"}})

    assert attempt(occurrences[1]["id"]) == attempt(MISSING)
    assert other.ok("list_schedules", {**RANGE, "scope": "shared"})["items"] == []

    _set(mcp, "schedule", occurrences[1]["parent_id"], "public")
    shared = other.ok("list_schedules", {**RANGE, "scope": "shared"})["items"]
    assert [item["instance_start"] for item in shared] == [item["instance_start"] for item in occurrences]
    assert {item["parent_id"] for item in shared} == {series["id"]}


def test_결과는_REST의_공개_범위를_줄인_것이다(mcp, items, rest):
    result = _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["Friend@Example.com"],
                  add_domains=["example.org"])
    status_code, stored = _stored(rest, "todo", items["todo"])
    assert status_code == 200
    assert result == compact(stored)
    assert (result["allowed_emails"], result["allowed_domains"]) == (["friend@example.com"], ["example.org"])
    assert "created_at" not in result


def test_같은_값으로_두_번_바꿔도_결과가_같다(mcp, items):
    first = _set(mcp, "meeting", items["meeting"], "public")
    assert _set(mcp, "meeting", items["meeting"], "public") == first


def test_이미_공유한_이메일과_도메인이_있을_때_이메일을_더하면_모두_남는다(mcp, items, rest):
    _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["a@example.com"], add_domains=["example.org"])

    result = mcp.ok("set_visibility", {"resource_type": "todo", "resource_id": items["todo"],
                                       "changes": {"add_emails": ["b@example.com"]}})

    assert (result["level"], result["allowed_emails"], result["allowed_domains"]) == (
        "allowed_emails", ["a@example.com", "b@example.com"], ["example.org"],
    )
    assert compact(_stored(rest, "todo", items["todo"])[1]) == result


def test_이메일을_빼면_그_이메일만_없어진다(mcp, items):
    _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["a@example.com", "b@example.com"],
         add_domains=["example.org"])

    result = mcp.ok("set_visibility", {"resource_type": "todo", "resource_id": items["todo"],
                                       "changes": {"remove_emails": ["a@example.com"]}})

    assert (result["allowed_emails"], result["allowed_domains"]) == (["b@example.com"], ["example.org"])


def test_다른_수준으로_바꾸면_이전_수준의_목록이_없어진다(mcp, items):
    _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["a@example.com"], add_domains=["example.org"])

    result = _set(mcp, "todo", items["todo"], "friends")

    assert result["level"] == "friends"
    assert (result.get("allowed_emails", []), result.get("allowed_domains", [])) == ([], [])


@pytest.mark.parametrize(
    "body",
    [
        {"level": "public", "add_emails": ["a@example.com"], "add_domains": ["example.com"]},
        {"level": "friends", "add_user_ids": ["member-3"]},
        {"level": "allowed_emails", "add_user_ids": ["member-3"], "add_domains": ["example.com"]},
        {"level": "private", "remove_emails": ["a@example.com"]},
        {"add_emails": ["a@example.com"]},
    ],
    ids=["공개에_이메일", "친구에_사용자", "허용_이메일에_사용자", "비공개에_이메일", "설정_없는_항목에_이메일"],
)
def test_수준이_쓰지_않는_목록을_주면_REST와_같은_오류이고_바뀌지_않는다(mcp, items, rest, body):
    before = _stored(rest, "todo", items["todo"])
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "changes": body})
    r = rest.patch(f"/v1/visibility/schedule/{items['schedule']}", body)

    assert error["status_code"] == r.status_code == 422
    assert error["detail"] == r.json()["message"]
    assert _stored(rest, "todo", items["todo"]) == before


def test_같은_항목을_더하면서_빼면_REST와_같은_422이고_바뀌지_않는다(mcp, items, rest):
    _set(mcp, "todo", items["todo"], "allowed_emails", add_emails=["a@example.com"])
    before = _stored(rest, "todo", items["todo"])
    body = {"add_emails": ["B@example.com"], "remove_emails": ["b@Example.com "]}

    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "changes": body})
    r = rest.patch(f"/v1/visibility/todo/{items['todo']}", body)

    assert r.status_code == 422
    assert error == {"status_code": 422, "detail": r.json()["detail"]}
    assert _stored(rest, "todo", items["todo"]) == before


def test_친구가_아닌_회원을_더하면_REST와_같은_오류다(mcp, items, rest):
    body = {"level": "selected", "add_user_ids": ["member-3"]}
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "changes": body})
    r = rest.patch(f"/v1/visibility/schedule/{items['schedule']}", body)
    assert error["status_code"] == r.status_code == 400
    assert error["detail"] == r.json()["message"]


# ============ 본문 검증 ============

def test_없는_수준은_REST와_같은_422다(mcp, items, rest):
    body = {"level": "everyone"}
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "changes": body})
    r = rest.patch(f"/v1/visibility/todo/{items['todo']}", body)
    assert r.status_code == 422
    assert error == {"status_code": 422, "detail": r.json()["detail"]}


def test_본문에_모르는_키가_있으면_바꾸지_않고_422다(mcp, items, rest):
    before = _stored(rest, "todo", items["todo"])
    error = mcp.error("set_visibility", {
        "resource_type": "todo", "resource_id": items["todo"], "changes": {"level": "public", "owner_id": "x"},
    })
    assert error == {"status_code": 422, "detail": [
        {"type": "extra_forbidden", "loc": ["changes", "owner_id"], "msg": "Extra inputs are not permitted"},
    ]}
    assert _stored(rest, "todo", items["todo"]) == before


def test_본문이_없으면_REST와_같은_422다(mcp, items, rest):
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"]})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["body"]]


def test_바꿀_필드가_없으면_REST와_같은_422이고_설정이_생기지_않는다(mcp, items, rest):
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "changes": {}})
    r = rest.patch(f"/v1/visibility/todo/{items['todo']}", {})
    assert r.status_code == 422
    assert error == {"status_code": 422, "detail": r.json()["detail"]}
    assert _stored(rest, "todo", items["todo"])[0] == 404


# ============ 주인 ============

def _not_found_cases(items: dict, other_items: dict) -> dict[str, tuple[str, str]]:
    return {
        "다른_회원의_것": ("meeting", other_items["meeting"]),
        "없는_것": ("meeting", MISSING),
        "종류가_다른_것": ("todo", items["meeting"]),
    }


def test_자기_것이_아니거나_없거나_종류가_다르면_모두_같은_오류이고_바뀌지_않는다(mcp, other, items, rest, client, tokens):
    other_meeting = other.ok("create_meeting", {"meeting": MEETING})["id"]
    other_before = client.get(f"/v1/visibility/meeting/{other_meeting}", headers=tokens.member("member-2"))
    before = {key: _stored(rest, key, items[key]) for key in items}
    errors = [
        mcp.error("set_visibility", {"resource_type": resource_type, "resource_id": resource_id,
                                     "changes": {"level": "public"}})
        for resource_type, resource_id in _not_found_cases(items, {"meeting": other_meeting}).values()
    ]
    assert errors[0]["status_code"] == 404
    assert errors[1:] == errors[:1] * 2
    after = client.get(f"/v1/visibility/meeting/{other_meeting}", headers=tokens.member("member-2"))
    assert (after.status_code, after.json()["message"]) == (other_before.status_code, other_before.json()["message"])
    assert {key: _stored(rest, key, items[key]) for key in items} == before


def test_공유받은_것의_공개_범위는_바꾸지_못하고_없는_것과_같다(mcp, other, items, rest):
    _set(mcp, "todo", items["todo"], "public")
    before = _stored(rest, "todo", items["todo"])
    assert other.ok("get_todo", {"todo_id": items["todo"]})["is_shared"] is True

    def attempt(resource_id):
        return other.error("set_visibility", {"resource_type": "todo", "resource_id": resource_id,
                                              "changes": {"level": "private"}})

    assert attempt(items["todo"]) == attempt(MISSING)
    assert _stored(rest, "todo", items["todo"]) == before


def test_공개_범위_scope가_있어도_게스트의_MCP_토큰으로는_바꾸지_못한다(client, tokens, items, rest):
    before = _stored(rest, "meeting", items["meeting"])
    guest = Mcp(client, mcp_token(tokens, READ, WRITE, VISIBILITY, sub="guest-1", schema_id="guest"))
    r = guest.call("set_visibility", {"resource_type": "meeting", "resource_id": items["meeting"],
                                      "changes": {"level": "public"}})
    assert r.status_code == 403
    assert r.json() == {"detail": "Guest accounts cannot use this endpoint"}
    assert _stored(rest, "meeting", items["meeting"]) == before


# ============ 경로 자리의 인자 ============

@pytest.fixture
def sent(monkeypatch):
    """REST 요청을 보내면 그 도구 이름을 담고 실패한다"""
    import app.mcp.common.call as call

    names = []

    async def recording(connection, user, entry, arguments):
        names.append(entry.tool.name)
        raise AssertionError("REST 요청을 보냈다")

    monkeypatch.setattr(call, "_send", recording)
    return names


RESOURCE_TYPES = [
    "timer", "MEETING", "Meeting", "meetings", "", " meeting", "meeting ", "meeting\n", "meeting/", "meeting/../todo", "..",
    "%2F", "meeting%2F", "meeting?level=public", "meeting#x", "../visibility/todo", ["meeting"], 1, True, {"a": 1},
]


@pytest.mark.parametrize("resource_type", RESOURCE_TYPES, ids=[repr(value) for value in RESOURCE_TYPES])
def test_종류가_일정_할_일_미팅_중_하나_그대로가_아니면_요청_없이_422다(mcp, items, sent, resource_type):
    error = mcp.error("set_visibility", {"resource_type": resource_type, "resource_id": items["meeting"],
                                         "changes": {"level": "public"}})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_type"]]
    assert sent == []


@pytest.mark.parametrize("resource_type", ["MEETING", "meetings", "timers"])
def test_종류가_틀리면_REST와_같은_모양의_오류이고_받는_값은_일정_할_일_미팅이다(mcp, items, rest, resource_type):
    error = mcp.error("set_visibility", {"resource_type": resource_type, "resource_id": items["meeting"],
                                         "changes": {"level": "public"}})
    r = rest.patch(f"/v1/visibility/{resource_type}/{items['meeting']}", {"level": "public"})
    assert r.status_code == 422

    def without_values(detail: list) -> list:
        return [{k: v for k, v in item.items() if k not in ("msg", "ctx")} for item in detail]

    assert error["status_code"] == 422
    assert without_values(error["detail"]) == without_values(r.json()["detail"])
    assert error["detail"][0]["msg"] == "Input should be 'schedule', 'todo' or 'meeting'"


def test_REST는_타이머의_공개_범위를_그대로_받는다(rest):
    r = rest.patch(f"/v1/visibility/timer/{MISSING}", {"level": "public"})
    assert r.status_code == 404


@pytest.mark.parametrize("arguments", [{"resource_type": None}, {}], ids=["null", "없음"])
def test_종류가_없으면_요청_없이_422다(mcp, items, sent, arguments):
    error = mcp.error("set_visibility", {"resource_id": items["meeting"], "changes": {"level": "public"},
                                         **arguments})
    assert error == {"status_code": 422, "detail": [
        {"type": "missing", "loc": ["path", "resource_type"], "msg": "Field required"},
    ]}
    assert sent == []


RESOURCE_IDS = ["not-a-uuid", "", "..", "a/b", f"{MISSING}/x", "%2F", f"{MISSING}?x=1", f"{MISSING}#x", 1, [MISSING]]


@pytest.mark.parametrize("resource_id", RESOURCE_IDS, ids=[repr(value) for value in RESOURCE_IDS])
def test_리소스_id가_UUID가_아니면_요청_없이_422다(mcp, sent, resource_id):
    error = mcp.error("set_visibility", {"resource_type": "meeting", "resource_id": resource_id,
                                         "changes": {"level": "public"}})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_id"]]
    assert sent == []


def test_종류와_리소스_id가_모두_틀리면_두_자리의_오류를_함께_낸다(mcp, sent):
    error = mcp.error("set_visibility", {"resource_type": "x", "resource_id": "y", "changes": {"level": "public"}})
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_type"], ["path", "resource_id"]]
    assert sent == []


@pytest.mark.parametrize("resource_type", ["schedule", "todo", "meeting"])
def test_enum의_값이면_REST로_요청한다(mcp, items, resource_type):
    assert _set(mcp, resource_type, items[resource_type], "public")["resource_type"] == resource_type


def _with_path_schema(schema: dict):
    def change(openapi: dict) -> None:
        for parameter in openapi["paths"]["/v1/visibility/{resource_type}/{resource_id}"]["patch"]["parameters"]:
            if parameter["name"] == "resource_type":
                parameter["schema"] = schema
    return change


@pytest.mark.parametrize(
    "schema",
    [{"type": "string"}, {"type": "integer"}, {"type": "integer", "enum": [1, 2]}, {"type": "string", "enum": []},
     {"type": "string", "format": "date"}],
    ids=["문자열", "정수", "정수_enum", "빈_enum", "날짜"],
)
def test_경로_자리가_UUID도_문자열_enum도_아니면_도구_정의를_만들_때_실패한다(schema):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    with pytest.raises(ValueError, match="set_visibility.*resource_type"):
        bind(TOOLS["set_visibility"], app.routes, openapi_with(_with_path_schema(schema)))


def test_경로_자리의_enum_값은_OpenAPI_문서에서_읽고_도구가_정한_값으로_줄인다():
    from app.main import app
    from app.mcp.server import _tools

    for name in ("get_visibility", "set_visibility"):
        entry = _tools(app)[name]
        assert entry.path_enums == {"resource_type": ("schedule", "todo", "meeting")}
        assert entry.definition.input_schema["properties"]["resource_type"]["enum"] == ["schedule", "todo", "meeting"]
    assert _tools(app)["get_meeting"].path_enums == {}


@pytest.mark.parametrize(
    "path_enums",
    [{"resource_type": ("meeting", "calendar")}, {"resource_type": ()}, {"resource_id": ("meeting",)},
     {"changes": ("meeting",)}],
    ids=["enum에_없는_값", "빈_값", "UUID_자리", "본문_인자"],
)
def test_도구가_정한_경로_enum_값이_비었거나_그_enum에_없으면_도구_정의를_만들_때_실패한다(path_enums):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    tool = TOOLS["set_visibility"].model_copy(update={"path_enums": path_enums})
    with pytest.raises(ValueError, match="set_visibility.*path_enums"):
        bind(tool, app.routes, openapi_with(lambda openapi: None))


# ============ 에이전트에 알리는 문구 ============

def test_도구_설명과_서버_안내는_공개_범위를_바꾸기_전에_사용자의_허락을_요구한다(mcp, client, tokens):
    from tests.mcp.conftest import LEGACY

    tools = {tool["name"]: tool for tool in mcp.post("tools/list").json()["result"]["tools"]}
    assert "YOU MUST have the user's explicit permission" in tools["set_visibility"]["description"]
    assert "Only the fields given change" in tools["set_visibility"]["description"]
    changes = tools["set_visibility"]["inputSchema"]["properties"]["changes"]["description"]
    assert "Changing level to a different level discards the lists of the previous level." in changes
    instructions = Mcp(client, mcp_token(tokens, READ), LEGACY).initialize().json()["result"]["instructions"]
    assert "Changing an item's visibility requires the user's explicit permission." in instructions
    for name in ("create_meeting", "get_meeting"):
        assert "set_visibility" in tools[name]["description"]
    assert tools["set_visibility"]["annotations"]["destructiveHint"] is True
    assert tools["get_visibility"]["annotations"]["readOnlyHint"] is True
    assert "never set, so it is private" in tools["get_visibility"]["description"]
    assert json.dumps(tools["set_visibility"]["inputSchema"]["properties"]["resource_type"]["enum"]) == json.dumps(
        ["schedule", "todo", "meeting"],
    )
