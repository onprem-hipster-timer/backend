"""MCP 서버의 HTTP 경로 (app/mcp/server.py)

- 2026-07-28 요청과 그 전 판(initialize 핸드셰이크)의 요청을 모두 stateless로 처리한다
- 잘못된 JSON-RPC, 모르는 메서드·도구, 배치, 큰 본문은 DB에 닿지 않고 판의 규칙대로 답한다
- 보호 리소스 메타데이터 (RFC 9728)
- MCP_RESOURCE가 비어 있으면 /mcp와 메타데이터는 404
- Origin 헤더 확인, 출처 확인 헤더(ORIGIN_VERIFY_*)를 켠 배포
"""
import json
import uuid
from pathlib import Path

import pytest
from sqlmodel import Session

from app.models.todo import Todo
from tests.mcp.conftest import (
    ACCEPT, LEGACY, MCP_RESOURCE, METADATA, MISSING_CHALLENGE, MODERN, READ, WRITE, Mcp, mcp_token, without_description,
    openapi_with, reset_tool_definitions, started,
)


def _raw(client, body: bytes | str, headers: dict, version: str = MODERN):
    return client.post(
        "/mcp", content=body,
        headers={**ACCEPT, "Content-Type": "application/json", "MCP-Protocol-Version": version, **headers},
    )


# ============ 두 판 ============

def test_2026_07_28_클라이언트는_핸드셰이크_없이_목록과_도구를_부른다(mcp):
    discover = mcp.post("server/discover")
    assert discover.status_code == 200
    assert MODERN in discover.json()["result"]["supportedVersions"]

    tools = mcp.post("tools/list").json()["result"]["tools"]
    assert {tool["name"] for tool in tools} == {
        "list_schedules", "get_schedule", "create_schedule", "update_schedule", "delete_schedule",
        "list_todos", "get_todo", "create_todo", "update_todo", "delete_todo", "list_todo_groups", "create_todo_group",
        "list_meetings", "get_meeting", "create_meeting", "update_meeting", "delete_meeting",
        "join_meeting", "set_meeting_availability", "get_meeting_availability", "get_meeting_result",
        "list_tag_groups", "get_visibility", "set_visibility",
    }
    assert mcp.ok("list_todos")["items"] == []


def test_그_전_판의_클라이언트는_initialize_뒤에_목록과_도구를_부른다(client, tokens):
    legacy = Mcp(client, mcp_token(tokens, READ, WRITE), LEGACY)
    init = legacy.initialize()
    assert init.status_code == 200
    assert init.json()["result"]["protocolVersion"] == LEGACY
    assert "mcp-session-id" not in init.headers

    assert client.post("/mcp", headers={**ACCEPT, **legacy.headers, "MCP-Protocol-Version": LEGACY},
                       json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    assert len(legacy.post("tools/list").json()["result"]["tools"]) == 24
    created = legacy.ok("create_todo", {"todo": {"title": "그 전 판"}})
    assert [item["id"] for item in legacy.ok("list_todos")["items"]] == [created["id"]]


def test_세션_id를_만들지도_돌려주지도_않는다(mcp):
    r = mcp.post("tools/list", headers={"Mcp-Session-Id": "abc"})
    assert r.status_code == 200
    assert "mcp-session-id" not in r.headers


def test_응답은_JSON이다(mcp):
    r = mcp.call("list_todos")
    assert r.headers["content-type"].startswith("application/json")


def test_도구_정의에는_한국어_설명과_모델_이름과_참조가_없다(mcp):
    text = json.dumps(mcp.post("tools/list").json()["result"]["tools"], ensure_ascii=False)
    assert "$ref" not in text
    assert not any("가" <= ch <= "힣" for ch in text)


def test_변경_목록_구독은_제공하지_않는다(mcp):
    r = mcp.post("subscriptions/listen", {"notifications": {}})
    assert r.status_code in (404, 406)


# ============ DB에 닿지 않는 거절 ============

@pytest.fixture
def no_db(db_sessions):
    yield
    assert db_sessions.opened == []


def test_JSON이_아닌_본문은_Parse_error다(client, tokens, no_db):
    r = _raw(client, "{not json", mcp_token(tokens, READ, WRITE))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32700


def test_배치_요청은_처리하지_않는다(client, tokens, no_db):
    batch = [{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
    r = _raw(client, json.dumps(batch), mcp_token(tokens, READ, WRITE))
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32600


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_JSON_RPC_모양이_아닌_요청은_거절한다(client, tokens, no_db, version):
    r = _raw(client, json.dumps({"id": 1, "method": "tools/list"}), mcp_token(tokens, READ, WRITE), version)
    assert r.status_code == 400


def test_모르는_메서드는_404와_Method_not_found다(mcp, no_db):
    r = mcp.post("resources/list")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == -32601


def test_모르는_도구는_Invalid_params다(mcp, no_db):
    r = mcp.call("drop_everything")
    assert r.status_code == 400
    assert r.json()["error"] == {"code": -32602, "message": "Unknown tool: drop_everything"}


def test_모르는_판은_지원하는_판을_알려_준다(client, tokens, no_db):
    meta = {"io.modelcontextprotocol/protocolVersion": "2099-01-01", "io.modelcontextprotocol/clientCapabilities": {}}
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"_meta": meta}}
    r = _raw(client, json.dumps(body), mcp_token(tokens, READ, WRITE) | {"Mcp-Method": "tools/list"}, "2099-01-01")
    assert r.status_code == 400
    assert MODERN in json.dumps(r.json())


def test_Mcp_Name_헤더가_본문과_다르면_거절한다(mcp, no_db):
    r = mcp.post("tools/call", {"name": "list_todos", "arguments": {}}, headers={"Mcp-Name": "get_todo"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32020


def test_본문이_상한을_넘으면_413이다(client, tokens, no_db):
    from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE

    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {"x": "a" * DEFAULT_MAX_REQUEST_BODY_SIZE}})
    assert _raw(client, body, mcp_token(tokens, READ, WRITE)).status_code == 413


def test_JSON이_아닌_Content_Type은_거절한다(client, tokens, no_db):
    r = client.post("/mcp", content=b"{}", headers={**ACCEPT, "Content-Type": "text/plain",
                                                    "MCP-Protocol-Version": MODERN, **mcp_token(tokens, READ)})
    assert r.status_code == 400


def test_알림은_202로_받고_처리하지_않는다(client, tokens, no_db):
    r = _raw(client, json.dumps({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}),
             mcp_token(tokens, READ, WRITE))
    assert r.status_code == 202


@pytest.mark.parametrize("method", ["get", "delete"])
def test_POST가_아니면_인증보다_먼저_405다(client, method, no_db):
    r = getattr(client, method)("/mcp")
    assert r.status_code == 405
    assert r.headers["allow"] == "POST"


def test_토큰이_없으면_DB에_닿지_않고_error_없이_scope를_알리는_401이다(client, no_db):
    r = _raw(client, json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}), {})
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == MISSING_CHALLENGE


def test_요청의_Host가_무엇이든_받는다(mcp):
    """앞단을 거친 요청의 Host는 backend의 주소다. Host로 거절하지 않는다"""
    assert mcp.post("tools/list", headers={"Host": "api-abc123-an.a.run.app"}).status_code == 200
    assert mcp.post("tools/list", headers={"Host": "internal.example.net:8443"}).status_code == 200


def test_목록과_핸드셰이크는_DB에_닿지_않는다(mcp, client, no_db):
    assert mcp.post("tools/list").status_code == 200
    assert mcp.post("server/discover").status_code == 200
    assert Mcp(client, mcp.headers, LEGACY).initialize().status_code == 200


# ============ Origin ============

def test_허용하지_않은_Origin은_인증보다_먼저_403이다(client, mcp_on, no_db):
    mcp_on("CORS_ALLOWED_ORIGINS", "https://app.example.com")
    r = _raw(client, "{}", {"Origin": "https://evil.example.net"})
    assert r.status_code == 403
    assert "WWW-Authenticate" not in r.headers


def test_허용한_Origin과_Origin이_없는_요청은_통과한다(mcp, mcp_on):
    mcp_on("CORS_ALLOWED_ORIGINS", "https://app.example.com")
    assert mcp.post("tools/list", headers={"Origin": "https://app.example.com"}).status_code == 200
    assert mcp.post("tools/list").status_code == 200


def test_CORS_허용_출처가_별표면_모든_Origin을_받는다(mcp, mcp_on):
    mcp_on("CORS_ALLOWED_ORIGINS", "*")
    assert mcp.post("tools/list", headers={"Origin": "https://any.example.net"}).status_code == 200


# ============ 출처 확인 헤더 (ORIGIN_VERIFY_*) ============

@pytest.fixture
def origin_verify(mcp_on):
    mcp_on("ORIGIN_VERIFY_HEADER", "X-Origin-Verify")
    mcp_on("ORIGIN_VERIFY_SECRET", "s3cret")
    return {"X-Origin-Verify": "s3cret"}


def test_출처_확인을_켜면_헤더가_없는_MCP_요청과_메타데이터_요청은_403이다(mcp, client, origin_verify):
    assert mcp.post("tools/list").status_code == 403
    assert client.get(METADATA_PATH).status_code == 403


def test_출처_확인을_켜도_헤더가_맞으면_MCP와_메타데이터가_동작한다(mcp, client, origin_verify):
    assert mcp.post("tools/list", headers=origin_verify).status_code == 200
    assert mcp.post("tools/call", {"name": "list_todos", "arguments": {}}, headers=origin_verify).status_code == 200
    assert client.get(METADATA_PATH, headers=origin_verify).status_code == 200


# ============ 보호 리소스 메타데이터 ============

EXPECTED_METADATA = {
    "resource": MCP_RESOURCE,
    "authorization_servers": ["http://localhost:2614/auth/"],
    "scopes_supported": ["mcp:read", "mcp:write", "mcp:visibility"],
    "bearer_methods_supported": ["header"],
}


METADATA_PATH = "/.well-known/oauth-protected-resource/mcp"


def test_메타데이터는_인증_없이_MCP_resource와_발급자와_scope를_알린다(client, no_db):
    r = client.get(METADATA_PATH)
    assert r.status_code == 200
    assert r.json() == EXPECTED_METADATA


@pytest.mark.parametrize("resource", ["https://mcp.example.com", "https://api.example.com/mcp"])
def test_메타데이터는_경로가_있든_없든_MCP_resource를_그대로_알리고_mcp_경로에_맞춘_곳에만_있다(client, mcp_on, resource):
    mcp_on("MCP_RESOURCE", resource)
    assert client.get(METADATA_PATH).json()["resource"] == resource


@pytest.mark.parametrize(
    "path",
    ["/.well-known/oauth-protected-resource", "/.well-known/oauth-protected-resource/other",
     "/.well-known/oauth-protected-resource/mcp/x"],
)
def test_그_밖의_메타데이터_경로는_404다(client, path):
    assert client.get(path).status_code == 404


def test_메타데이터는_설정의_scope_이름을_따른다(client, mcp_on):
    mcp_on("MCP_READ_SCOPE", "calendar.read")
    mcp_on("MCP_WRITE_SCOPE", "calendar.write")
    mcp_on("MCP_VISIBILITY_SCOPE", "calendar.share")
    assert client.get(METADATA_PATH).json()["scopes_supported"] == [
        "calendar.read", "calendar.write", "calendar.share",
    ]


@pytest.mark.parametrize(
    ("mcp_resource", "url"),
    [
        ("https://mcp.example.com", "https://mcp.example.com/.well-known/oauth-protected-resource"),
        ("https://api.example.com/mcp", "https://api.example.com/.well-known/oauth-protected-resource/mcp"),
    ],
)
def test_401과_403의_resource_metadata는_MCP_resource에서_만들고_요청의_Host를_따르지_않는다(client, tokens, mcp_resource, url):
    host = {"Host": "internal.example.net"}
    assert _raw(client, "{}", host).headers["WWW-Authenticate"] == (
        f'Bearer scope="mcp:read mcp:write mcp:visibility", resource_metadata="{url}"'
    )
    assert without_description(_raw(client, "{}", host | mcp_token(tokens, aud=[mcp_resource])).headers["WWW-Authenticate"]) == (
        f'Bearer error="insufficient_scope", scope="mcp:read", resource_metadata="{url}"'
    )


# ============ 설정 ============

def test_scope_이름은_요청할_때의_설정을_따른다(client, mcp_on, tokens):
    mcp_on("MCP_READ_SCOPE", "calendar.read")
    mcp_on("MCP_WRITE_SCOPE", "calendar.write")
    mcp_on("MCP_VISIBILITY_SCOPE", "calendar.share")
    r = Mcp(client, mcp_token(tokens, READ, WRITE)).post("tools/list")
    assert r.status_code == 403
    assert without_description(r.headers["WWW-Authenticate"]) == (
        f'Bearer error="insufficient_scope", scope="calendar.read", resource_metadata="{METADATA}"'
    )
    r = Mcp(client, mcp_token(tokens, "calendar.read")).call("create_todo", {"todo": {"title": "쓰기"}})
    assert without_description(r.headers["WWW-Authenticate"]) == (
        f'Bearer error="insufficient_scope", scope="calendar.read calendar.write", resource_metadata="{METADATA}"'
    )
    assert _raw(client, "{}", {}).headers["WWW-Authenticate"] == (
        f'Bearer scope="calendar.read calendar.write calendar.share", resource_metadata="{METADATA}"'
    )
    assert Mcp(client, mcp_token(tokens, "calendar.read")).post("tools/list").status_code == 200


def test_공개_범위_scope_이름은_요청할_때의_설정을_따른다(client, mcp_on, tokens):
    mcp_on("MCP_VISIBILITY_SCOPE", "calendar.share")
    arguments = {"resource_type": "todo", "resource_id": str(uuid.UUID(int=1)), "changes": {"level": "public"}}
    r = Mcp(client, mcp_token(tokens, READ, WRITE, "mcp:visibility")).call("set_visibility", arguments)
    assert r.status_code == 403
    assert without_description(r.headers["WWW-Authenticate"]) == (
        f'Bearer error="insufficient_scope", scope="mcp:read calendar.share", resource_metadata="{METADATA}"'
    )
    # 공개 범위 scope를 통과하면 REST가 없는 할 일로 답한다
    assert Mcp(client, mcp_token(tokens, READ, "calendar.share")).error("set_visibility", arguments)["status_code"] == 404


def test_OIDC를_켠_채_기동해도_요청할_때_끄면_토큰_없이_mock_사용자다(client, mcp_on, db):
    mcp_on("OIDC_ENABLED", False)
    created = Mcp(client, {}).ok("create_todo", {"todo": {"title": "개발"}})
    assert _owner(db, created["id"]) == "test-user-id"


def test_OIDC를_끄면_토큰_없이_mock_사용자로_도구를_부른다(mcp_on, monkeypatch, db):
    mcp_on("OIDC_ENABLED", False)
    with started(monkeypatch) as client:
        created = Mcp(client, {}).ok("create_todo", {"todo": {"title": "개발"}})
    assert _owner(db, created["id"]) == "test-user-id"


def _owner(db, todo_id: str) -> str:
    """할 일 주인 (도구 결과에는 자기 것의 owner_id가 없다)"""
    with Session(db) as session:
        return session.get(Todo, uuid.UUID(todo_id)).owner_id


def test_MCP를_끈_채_기동하면_나중에_켜도_404다(mcp_on, monkeypatch, tokens):
    mcp_on("MCP_RESOURCE", "")
    with started(monkeypatch) as client:
        mcp_on("MCP_RESOURCE", MCP_RESOURCE)
        assert Mcp(client, mcp_token(tokens, READ, WRITE)).post("tools/list").status_code == 404


# ============ 기능 꺼짐 ============

@pytest.fixture
def mcp_off(mcp_on):
    mcp_on("MCP_RESOURCE", "")


@pytest.mark.parametrize("method", ["get", "post", "delete"])
def test_MCP를_끄면_mcp는_모든_메서드에서_404다(client, tokens, mcp_off, method, no_db):
    r = getattr(client, method)("/mcp", headers=mcp_token(tokens, READ, WRITE))
    assert r.status_code == 404
    assert r.json() == {"detail": "Not Found"}


def test_MCP를_끄면_메타데이터는_404다(client, mcp_off):
    assert client.get(METADATA_PATH).status_code == 404


def test_MCP를_끄면_mcp는_요청_한도도_세지_않는다(client, mcp_off, mcp_on):
    mcp_on("RATE_LIMIT_ENABLED", True)
    r = client.post("/mcp")
    assert r.status_code == 404
    assert "X-RateLimit-Limit" not in r.headers


def test_MCP를_끄면_앱의_API는_그대로다(client, tokens, mcp_off):
    assert client.get("/v1/users/me", headers=tokens.member()).status_code == 200


# ============ 도구 목록 ============

TOOLS_LIST = Path(__file__).with_name("tools_list.json")


def test_도구_목록은_tools_list_json과_같다(mcp):
    tools = mcp.post("tools/list").json()["result"]["tools"]
    assert tools == json.loads(TOOLS_LIST.read_text(encoding="utf-8"))


def test_버전을_숨기고_문서를_끈_앱도_같은_도구_목록을_낸다(mcp, monkeypatch):
    from app.main import app

    monkeypatch.setattr(app, "version", None)
    monkeypatch.setattr(app, "openapi_url", None)
    reset_tool_definitions()
    try:
        tools = mcp.post("tools/list").json()["result"]["tools"]
    finally:
        reset_tool_definitions()
    assert tools == json.loads(TOOLS_LIST.read_text(encoding="utf-8"))


def _rename_timezone(openapi: dict) -> None:
    for parameter in openapi["paths"]["/v1/todos/{todo_id}"]["get"]["parameters"]:
        if parameter["name"] == "timezone":
            parameter["name"] = "tz"


def _add_query(openapi: dict) -> None:
    openapi["paths"]["/v1/todos/{todo_id}"]["get"]["parameters"].append(
        {"name": "fields", "in": "query", "required": False, "schema": {"type": "string"}},
    )


def _text_todo_id(openapi: dict) -> None:
    for parameter in openapi["paths"]["/v1/todos/{todo_id}"]["get"]["parameters"]:
        if parameter["name"] == "todo_id":
            parameter["schema"] = {"type": "string"}


@pytest.mark.parametrize(
    "change", [_rename_timezone, _add_query, _text_todo_id], ids=["이름을_바꾼_쿼리", "새_쿼리", "UUID가_아닌_경로_자리"],
)
def test_REST_경로의_인자가_바뀌면_도구_정의를_만들_때_실패한다(change):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    with pytest.raises(ValueError, match="get_todo"):
        bind(TOOLS["get_todo"], app.routes, openapi_with(change))


@pytest.mark.parametrize(
    "update",
    [
        {"arguments": {"todo_id": None}},
        {"arguments": {"todo_id": None, "timezone": None, "priority": None}},
        {"arguments": {"todo_id": None, "timezone": None, "todo": None}, "body": "todo"},
    ],
    ids=["빠진_인자", "REST에_없는_인자", "본문_없는_경로의_body"],
)
def test_도구의_인자가_REST_경로의_인자와_다르면_도구_정의를_만들_때_실패한다(update):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    with pytest.raises(ValueError, match="get_todo"):
        bind(TOOLS["get_todo"].model_copy(update=update), app.routes, app.openapi())


def test_REST_경로에_full_쿼리가_생기면_도구_정의를_만들_때_실패한다():
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    def add_full(openapi: dict) -> None:
        openapi["paths"]["/v1/todos/{todo_id}"]["get"]["parameters"].append(
            {"name": "full", "in": "query", "required": False, "schema": {"type": "boolean"}},
        )

    tool = TOOLS["get_todo"].model_copy(update={"arguments": {**TOOLS["get_todo"].arguments, "full": None}})
    with pytest.raises(ValueError, match="local"):
        bind(tool, app.routes, openapi_with(add_full))


def _not_mounted():
    return {}


def _twice(routes: list) -> list:
    from fastapi.routing import APIRoute

    return [*routes, APIRoute("/v1/todos/{todo_id}/copy", _route_of("get_todo"), methods=["GET"])]


def _two_methods(routes: list) -> list:
    from fastapi.routing import APIRoute

    return [APIRoute("/v1/todos/{todo_id}", _route_of("get_todo"), methods=["GET", "POST"])]


def _route_of(name: str):
    from app.mcp.registry import TOOLS

    return TOOLS[name].route


@pytest.mark.parametrize(
    ("route", "routes"),
    [(_not_mounted, lambda routes: routes), (None, _twice), (None, _two_methods)],
    ids=["앱에_붙지_않은_함수", "두_번_붙은_함수", "메서드가_둘인_경로"],
)
def test_도구의_REST_경로_함수가_앱에_한_번_메서드_하나로_붙어_있지_않으면_도구_정의를_만들_때_실패한다(route, routes):
    from app.main import app
    from app.mcp.common.bind import bind
    from app.mcp.registry import TOOLS

    entry = TOOLS["get_todo"] if route is None else TOOLS["get_todo"].model_copy(update={"route": route})
    with pytest.raises(ValueError, match="get_todo: .* must be mounted once with one method"):
        bind(entry, routes(list(app.routes)), app.openapi())
