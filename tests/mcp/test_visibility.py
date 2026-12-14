"""MCP 공개 범위 도구 (app/mcp/visibility/tools.py)

- set_visibility는 PUT /v1/visibility/{resource_type}/{resource_id}를 부른다. 결과는 REST 응답을 도구의 결과 모양으로 줄인 것이다
- 미팅을 public으로 바꾸면 allow_guests를 켤 수 있고 다른 회원이 볼 수 있다. private으로 되돌리면 다시 없는 것과 같다
- 다른 회원의 것, 없는 것, 공유받은 것, 종류가 다른 것은 모두 같은 오류이고 아무것도 바뀌지 않는다
- resource_type은 schedule, todo, meeting 중 하나 그대로, resource_id는 UUID만 받는다. 그 밖의 값(timer 포함)은
  REST 요청 없이 422(loc ["path", 이름])다
- 본문 검증은 REST가 한다
"""
import json
import uuid

import pytest

from app.domain.meeting.service import ALLOW_GUESTS_REQUIRES_PUBLIC
from app.mcp.common.result import compact
from tests.mcp.conftest import READ, WRITE, Mcp, mcp_token

START = "2024-01-01T10:00:00Z"
END = "2024-01-01T12:00:00Z"
RANGE = {"start_date": "2024-01-01T00:00:00Z", "end_date": "2024-01-31T23:59:59Z"}
MEETING = {
    "title": "회식", "start_date": "2024-01-08", "end_date": "2024-01-12", "timezone": "Asia/Seoul", "mode": "daily",
}
MISSING = str(uuid.UUID(int=1))


@pytest.fixture
def items(mcp):
    """member-1의 일정 하나, 할 일 하나, 미팅 하나"""
    schedule = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END}})
    todo = mcp.ok("create_todo", {"todo": {"title": "할 일"}})
    meeting = mcp.ok("create_meeting", {"meeting": MEETING})
    return {"schedule": schedule["id"], "todo": todo["id"], "meeting": meeting["id"]}


@pytest.fixture
def owner_rest(client, tokens):
    """member-1의 앱 토큰으로 REST를 부른다"""
    headers = tokens.member("member-1")

    class Rest:
        def get(self, path, **params):
            return client.get(path, params=params, headers=headers)

        def put(self, path, body):
            return client.put(path, json=body, headers=headers)

    return Rest()


def _set(client: Mcp, resource_type: str, resource_id: str, level: str, **fields) -> dict:
    return client.ok("set_visibility", {
        "resource_type": resource_type, "resource_id": resource_id, "visibility": {"level": level, **fields},
    })


def _stored(owner_rest, resource_type: str, resource_id: str) -> tuple:
    """주인이 REST로 보는 공개 범위 (상태 코드와 본문)"""
    r = owner_rest.get(f"/v1/visibility/{resource_type}/{resource_id}")
    return r.status_code, {k: v for k, v in r.json().items() if k not in ("error_id", "timestamp")}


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
                                            "visibility": {"level": "public"}})

    assert attempt(occurrences[1]["id"]) == attempt(MISSING)
    assert other.ok("list_schedules", {**RANGE, "scope": "shared"})["items"] == []

    _set(mcp, "schedule", occurrences[1]["parent_id"], "public")
    shared = other.ok("list_schedules", {**RANGE, "scope": "shared"})["items"]
    assert [item["instance_start"] for item in shared] == [item["instance_start"] for item in occurrences]
    assert {item["parent_id"] for item in shared} == {series["id"]}


def test_결과는_REST의_공개_범위를_줄인_것이다(mcp, items, owner_rest):
    result = _set(mcp, "todo", items["todo"], "allowed_emails", allowed_emails=["Friend@Example.com"],
                  allowed_domains=["example.org"])
    status_code, stored = _stored(owner_rest, "todo", items["todo"])
    assert status_code == 200
    assert result == compact(stored)
    assert (result["allowed_emails"], result["allowed_domains"]) == (["friend@example.com"], ["example.org"])
    assert "created_at" not in result


def test_같은_값으로_두_번_바꿔도_결과가_같다(mcp, items):
    first = _set(mcp, "meeting", items["meeting"], "public")
    assert _set(mcp, "meeting", items["meeting"], "public") == first


@pytest.mark.parametrize(
    "body",
    [
        {"level": "public", "allowed_emails": ["a@example.com"], "allowed_domains": ["example.com"]},
        {"level": "friends", "allowed_user_ids": ["member-3"]},
        {"level": "selected"},
        {"level": "allowed_emails"},
        {"level": "allowed_emails", "allowed_user_ids": ["member-3"], "allowed_domains": ["example.com"]},
        {"level": "private", "allowed_emails": ["a@example.com"]},
    ],
    ids=["공개에_이메일", "친구에_사용자", "선택한_친구_목록_없음", "허용_이메일_목록_없음", "허용_이메일에_사용자", "비공개에_이메일"],
)
def test_목록을_쓰지_않는_수준에_목록을_주면_REST와_같게_처리한다(mcp, items, owner_rest, body):
    through_mcp = mcp.ok("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "visibility": body})
    r = owner_rest.put(f"/v1/visibility/schedule/{items['schedule']}", body)
    assert r.status_code == 200, r.text

    def comparable(value: dict) -> dict:
        return {k: v for k, v in compact(value).items() if k not in ("id", "resource_id", "resource_type")}

    assert comparable(through_mcp) == comparable(r.json())


def test_친구가_아닌_회원을_선택한_친구로_주면_REST와_같은_오류다(mcp, items, owner_rest):
    body = {"level": "selected", "allowed_user_ids": ["member-3"]}
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "visibility": body})
    r = owner_rest.put(f"/v1/visibility/schedule/{items['schedule']}", body)
    assert error["status_code"] == r.status_code >= 400
    assert error["detail"] == r.json().get("detail", r.json().get("message"))


# ============ 본문 검증 ============

def test_없는_수준은_REST와_같은_422다(mcp, items, owner_rest):
    body = {"level": "everyone"}
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"], "visibility": body})
    r = owner_rest.put(f"/v1/visibility/todo/{items['todo']}", body)
    assert r.status_code == 422
    assert error == {"status_code": 422, "detail": r.json()["detail"]}


def test_본문에_모르는_키가_있으면_바꾸지_않고_422다(mcp, items, owner_rest):
    before = _stored(owner_rest, "todo", items["todo"])
    error = mcp.error("set_visibility", {
        "resource_type": "todo", "resource_id": items["todo"], "visibility": {"level": "public", "owner_id": "x"},
    })
    assert error == {"status_code": 422, "detail": [
        {"type": "extra_forbidden", "loc": ["visibility", "owner_id"], "msg": "Extra inputs are not permitted"},
    ]}
    assert _stored(owner_rest, "todo", items["todo"]) == before


def test_본문이_없으면_REST와_같은_422다(mcp, items, owner_rest):
    error = mcp.error("set_visibility", {"resource_type": "todo", "resource_id": items["todo"]})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["body"]]


# ============ 주인 ============

def _not_found_cases(items: dict, other_items: dict) -> dict[str, tuple[str, str]]:
    return {
        "다른_회원의_것": ("meeting", other_items["meeting"]),
        "없는_것": ("meeting", MISSING),
        "종류가_다른_것": ("todo", items["meeting"]),
    }


def test_자기_것이_아니거나_없거나_종류가_다르면_모두_같은_오류이고_바뀌지_않는다(mcp, other, items, owner_rest, client, tokens):
    other_meeting = other.ok("create_meeting", {"meeting": MEETING})["id"]
    other_before = client.get(f"/v1/visibility/meeting/{other_meeting}", headers=tokens.member("member-2"))
    before = {key: _stored(owner_rest, key, items[key]) for key in items}
    errors = [
        mcp.error("set_visibility", {"resource_type": resource_type, "resource_id": resource_id,
                                     "visibility": {"level": "public"}})
        for resource_type, resource_id in _not_found_cases(items, {"meeting": other_meeting}).values()
    ]
    assert errors[0]["status_code"] == 404
    assert errors[1:] == errors[:1] * 2
    after = client.get(f"/v1/visibility/meeting/{other_meeting}", headers=tokens.member("member-2"))
    assert (after.status_code, after.json()["message"]) == (other_before.status_code, other_before.json()["message"])
    assert {key: _stored(owner_rest, key, items[key]) for key in items} == before


def test_공유받은_것의_공개_범위는_바꾸지_못하고_없는_것과_같다(mcp, other, items, owner_rest):
    _set(mcp, "todo", items["todo"], "public")
    before = _stored(owner_rest, "todo", items["todo"])
    assert other.ok("get_todo", {"todo_id": items["todo"]})["is_shared"] is True

    def attempt(resource_id):
        return other.error("set_visibility", {"resource_type": "todo", "resource_id": resource_id,
                                              "visibility": {"level": "private"}})

    assert attempt(items["todo"]) == attempt(MISSING)
    assert _stored(owner_rest, "todo", items["todo"]) == before


def test_게스트의_MCP_토큰으로는_바꾸지_못한다(client, tokens, items, owner_rest):
    before = _stored(owner_rest, "meeting", items["meeting"])
    guest = Mcp(client, mcp_token(tokens, READ, WRITE, sub="guest-1", schema_id="guest"))
    r = guest.call("set_visibility", {"resource_type": "meeting", "resource_id": items["meeting"],
                                      "visibility": {"level": "public"}})
    assert r.status_code == 403
    assert _stored(owner_rest, "meeting", items["meeting"]) == before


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
                                         "visibility": {"level": "public"}})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_type"]]
    assert sent == []


@pytest.mark.parametrize("resource_type", ["MEETING", "meetings", "timers"])
def test_종류가_틀리면_REST와_같은_모양의_오류이고_받는_값은_일정_할_일_미팅이다(mcp, items, owner_rest, resource_type):
    error = mcp.error("set_visibility", {"resource_type": resource_type, "resource_id": items["meeting"],
                                         "visibility": {"level": "public"}})
    r = owner_rest.put(f"/v1/visibility/{resource_type}/{items['meeting']}", {"level": "public"})
    assert r.status_code == 422

    def without_values(detail: list) -> list:
        return [{k: v for k, v in item.items() if k not in ("msg", "ctx")} for item in detail]

    assert error["status_code"] == 422
    assert without_values(error["detail"]) == without_values(r.json()["detail"])
    assert error["detail"][0]["msg"] == "Input should be 'schedule', 'todo' or 'meeting'"


def test_REST는_타이머의_공개_범위를_그대로_받는다(owner_rest):
    r = owner_rest.put(f"/v1/visibility/timer/{MISSING}", {"level": "public"})
    assert r.status_code == 404


@pytest.mark.parametrize("arguments", [{"resource_type": None}, {}], ids=["null", "없음"])
def test_종류가_없으면_요청_없이_422다(mcp, items, sent, arguments):
    error = mcp.error("set_visibility", {"resource_id": items["meeting"], "visibility": {"level": "public"},
                                         **arguments})
    assert error == {"status_code": 422, "detail": [
        {"type": "missing", "loc": ["path", "resource_type"], "msg": "Field required"},
    ]}
    assert sent == []


RESOURCE_IDS = ["not-a-uuid", "", "..", "a/b", f"{MISSING}/x", "%2F", f"{MISSING}?x=1", f"{MISSING}#x", 1, [MISSING]]


@pytest.mark.parametrize("resource_id", RESOURCE_IDS, ids=[repr(value) for value in RESOURCE_IDS])
def test_리소스_id가_UUID가_아니면_요청_없이_422다(mcp, sent, resource_id):
    error = mcp.error("set_visibility", {"resource_type": "meeting", "resource_id": resource_id,
                                         "visibility": {"level": "public"}})
    assert error["status_code"] == 422
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_id"]]
    assert sent == []


def test_종류와_리소스_id가_모두_틀리면_두_자리의_오류를_함께_낸다(mcp, sent):
    error = mcp.error("set_visibility", {"resource_type": "x", "resource_id": "y", "visibility": {"level": "public"}})
    assert [item["loc"] for item in error["detail"]] == [["path", "resource_type"], ["path", "resource_id"]]
    assert sent == []


@pytest.mark.parametrize("resource_type", ["schedule", "todo", "meeting"])
def test_enum의_값이면_REST로_요청한다(mcp, items, resource_type):
    assert _set(mcp, resource_type, items[resource_type], "public")["resource_type"] == resource_type


def _with_path_schema(schema: dict):
    def change(openapi: dict) -> None:
        for parameter in openapi["paths"]["/v1/visibility/{resource_type}/{resource_id}"]["put"]["parameters"]:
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
    from tests.mcp.test_server import _openapi_with

    with pytest.raises(ValueError, match="set_visibility.*resource_type"):
        bind(TOOLS["set_visibility"], app.routes, _openapi_with(_with_path_schema(schema)))


def test_경로_자리의_enum_값은_OpenAPI_문서에서_읽고_도구가_정한_값으로_줄인다():
    from app.main import app
    from app.mcp.server import _tools

    entry = _tools(app)["set_visibility"]
    assert entry.path_enums == {"resource_type": ("schedule", "todo", "meeting")}
    assert entry.definition.input_schema["properties"]["resource_type"]["enum"] == ["schedule", "todo", "meeting"]
    assert _tools(app)["get_meeting"].path_enums == {}


@pytest.mark.parametrize(
    "path_enums",
    [{"resource_type": ("meeting", "calendar")}, {"resource_type": ()}, {"resource_id": ("meeting",)},
     {"visibility": ("meeting",)}],
    ids=["enum에_없는_값", "빈_값", "UUID_자리", "본문_인자"],
)
def test_도구가_정한_경로_enum_값이_비었거나_그_enum에_없으면_도구_정의를_만들_때_실패한다(path_enums):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS
    from tests.mcp.test_server import _openapi_with

    tool = TOOLS["set_visibility"].model_copy(update={"path_enums": path_enums})
    with pytest.raises(ValueError, match="set_visibility.*path_enums"):
        bind(tool, app.routes, _openapi_with(lambda openapi: None))


# ============ 에이전트에 알리는 문구 ============

def test_도구_설명과_서버_안내는_공개_범위를_바꾸기_전에_사용자의_허락을_요구한다(mcp, client, tokens):
    from tests.mcp.conftest import LEGACY

    tools = {tool["name"]: tool for tool in mcp.post("tools/list").json()["result"]["tools"]}
    assert "YOU MUST have the user's explicit permission" in tools["set_visibility"]["description"]
    instructions = Mcp(client, mcp_token(tokens, READ), LEGACY).initialize().json()["result"]["instructions"]
    assert "Changing an item's visibility requires the user's explicit permission." in instructions
    for name in ("create_meeting", "get_meeting"):
        assert "set_visibility" in tools[name]["description"]
    assert tools["set_visibility"]["annotations"]["destructiveHint"] is True
    assert json.dumps(tools["set_visibility"]["inputSchema"]["properties"]["resource_type"]["enum"]) == json.dumps(
        ["schedule", "todo", "meeting"],
    )
