"""MCP 경로의 경계 (본문 해석, scope, aud, 주인, 알림)

본문을 어떻게 적든 읽기 scope만 있는 토큰으로는 할 일이 지워지지 않고, 쓰기 도구는 호출한 사람의 것만 바꾼다.
"""
import base64
import json
import uuid

import pytest
from sqlmodel import Session

from app.models.todo import Todo
from tests.mcp.conftest import ACCEPT, LEGACY, MCP_RESOURCE, MODERN, READ, WRITE, Mcp, mcp_token

META = {"io.modelcontextprotocol/protocolVersion": MODERN, "io.modelcontextprotocol/clientCapabilities": {}}


@pytest.fixture
def todo_id(mcp):
    return mcp.ok("create_todo", {"todo": {"title": "지키는 할 일"}})["id"]


@pytest.fixture
def kept(db, todo_id):
    """시험이 끝난 뒤에도 할 일이 남아 있는지 확인한다"""
    yield
    with Session(db) as session:
        assert session.get(Todo, uuid.UUID(todo_id)) is not None


def _post(client, headers: dict, body: bytes | str, version: str = MODERN, extra: dict | None = None):
    sent = {**ACCEPT, "Content-Type": "application/json", "MCP-Protocol-Version": version, **headers, **(extra or {})}
    return client.post("/mcp", content=body, headers=sent)


def _call_body(name: str, todo_id: str, *, request_id: int | None = 1) -> dict:
    body = {"jsonrpc": "2.0", "method": "tools/call",
            "params": {"name": name, "arguments": {"todo_id": todo_id}, "_meta": META}}
    if request_id is not None:
        body["id"] = request_id
    return body


@pytest.fixture
def read_headers(tokens):
    return mcp_token(tokens, READ)


@pytest.fixture
def write_headers(tokens):
    return mcp_token(tokens, READ, WRITE)


# ============ 본문 해석 ============

def test_같은_키가_두_번_있으면_마지막_도구로_가려_쓰기_도구면_403이다(client, read_headers, todo_id, kept):
    raw = ('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"get_todo","name":"delete_todo",'
           f'"arguments":{{"todo_id":"{todo_id}"}},"_meta":{json.dumps(META)}}}}}')
    r = _post(client, read_headers, raw, extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"})
    assert r.status_code == 403


def test_같은_메서드_키가_두_번_있어도_마지막_메서드로_가린다(client, read_headers, todo_id, kept):
    raw = ('{"jsonrpc":"2.0","id":1,"method":"tools/list","method":"tools/call","params":{"name":"delete_todo",'
           f'"arguments":{{"todo_id":"{todo_id}"}},"_meta":{json.dumps(META)}}}}}')
    r = _post(client, read_headers, raw, extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"})
    assert r.status_code == 403


def test_Mcp_Name_헤더가_읽기_도구인데_본문이_쓰기_도구면_헤더_불일치로_거절한다(client, read_headers, todo_id, kept):
    r = _post(client, read_headers, json.dumps(_call_body("delete_todo", todo_id)),
              extra={"Mcp-Method": "tools/call", "Mcp-Name": "get_todo"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32020


def test_그_전_판_요청은_Mcp_Name_헤더가_읽기_도구여도_본문의_쓰기_도구로_가린다(client, read_headers, todo_id, kept):
    body = _call_body("delete_todo", todo_id)
    body["params"].pop("_meta")
    r = _post(client, read_headers, json.dumps(body), LEGACY, extra={"Mcp-Method": "tools/call", "Mcp-Name": "get_todo"})
    assert r.status_code == 403


def test_base64로_적은_Mcp_Name_헤더도_풀어서_가린다(client, read_headers, todo_id, kept):
    name = "=?base64?" + base64.b64encode(b"delete_todo").decode() + "?="
    r = _post(client, read_headers, json.dumps(_call_body("delete_todo", todo_id)),
              extra={"Mcp-Method": "tools/call", "Mcp-Name": name})
    assert r.status_code == 403


def test_이스케이프한_도구_이름도_풀어서_가린다(client, read_headers, todo_id, kept):
    raw = json.dumps(_call_body("delete_todo", todo_id)).replace("delete_todo", "delete\\u005ftodo")
    assert _post(client, read_headers, raw, extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"}).status_code == 403


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32", "utf-8-sig"])
def test_UTF_8이_아닌_인코딩의_본문으로도_지울_수_없다(client, read_headers, todo_id, kept, encoding):
    body = json.dumps(_call_body("delete_todo", todo_id)).encode(encoding)
    r = _post(client, read_headers, body, extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"})
    assert r.status_code in (400, 403)


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_그_전_판의_요청도_같은_기준으로_가린다(client, read_headers, todo_id, kept, version):
    body = _call_body("delete_todo", todo_id)
    if version == LEGACY:
        body["params"].pop("_meta")
    r = _post(client, read_headers, json.dumps(body), version,
              extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"} if version == MODERN else None)
    assert r.status_code == 403


@pytest.mark.parametrize("name", ["DELETE_TODO", "delete_todo ", " delete_todo", "delete-todo"])
def test_이름이_조금_다른_도구는_모르는_도구다(mcp, todo_id, kept, name):
    r = mcp.call(name, {"todo_id": todo_id})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == -32602


@pytest.mark.parametrize("name", [["delete_todo"], {"x": "delete_todo"}, None, 1])
def test_도구_이름이_문자열이_아니면_실행하지_않는다(client, write_headers, todo_id, kept, name):
    body = _call_body("x", todo_id)
    body["params"]["name"] = name
    assert _post(client, write_headers, json.dumps(body), extra={"Mcp-Method": "tools/call"}).status_code == 400


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_배치에_넣은_쓰기_도구_호출은_실행하지_않는다(client, write_headers, todo_id, kept, version):
    batch = [_call_body("delete_todo", todo_id, request_id=1), _call_body("delete_todo", todo_id, request_id=2)]
    assert _post(client, write_headers, json.dumps(batch), version).status_code == 400


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_id_없는_tools_call은_알림이라_실행하지_않는다(client, write_headers, todo_id, kept, version):
    body = _call_body("delete_todo", todo_id, request_id=None)
    r = _post(client, write_headers, json.dumps(body), version)
    assert r.status_code == 202


def test_id_없는_쓰기_도구_호출은_읽기_scope만_있어도_알림으로_받고_실행하지_않는다(client, read_headers, todo_id, kept):
    assert _post(client, read_headers, json.dumps(_call_body("delete_todo", todo_id, request_id=None))).status_code == 202


def test_본문의_판이_헤더와_다르면_실행하지_않는다(client, write_headers, todo_id, kept):
    body = _call_body("delete_todo", todo_id)
    body["params"]["_meta"] = {**META, "io.modelcontextprotocol/protocolVersion": LEGACY}
    r = _post(client, write_headers, json.dumps(body), extra={"Mcp-Method": "tools/call", "Mcp-Name": "delete_todo"})
    assert r.status_code == 400


def test_메서드_이름의_대소문자가_다르면_모르는_메서드다(client, write_headers, todo_id, kept):
    body = _call_body("delete_todo", todo_id)
    body["method"] = "tools/Call"
    r = _post(client, write_headers, json.dumps(body), extra={"Mcp-Method": "tools/Call"})
    assert r.status_code == 404


def test_큰_본문의_쓰기_도구_호출은_413이다(client, read_headers, todo_id, kept):
    from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE

    body = _call_body("delete_todo", todo_id)
    body["params"]["arguments"]["padding"] = "a" * DEFAULT_MAX_REQUEST_BODY_SIZE
    assert _post(client, read_headers, json.dumps(body)).status_code == 413


@pytest.mark.asyncio
async def test_나눠_온_본문은_모아서_가리고_받은_순서대로_SDK에_넘긴다():
    from app.mcp.server import _read_body, called_tool

    sent = [
        {"type": "http.request", "body": b'{"jsonrpc":"2.0","id":1,"method":"tools/call",', "more_body": True},
        {"type": "http.request", "body": b'"params":{"name":"delete_todo"}}', "more_body": False},
        {"type": "http.disconnect"},
    ]
    pending = iter(sent)

    async def receive():
        return next(pending)

    body, replay = await _read_body(receive)
    assert called_tool(body) == "delete_todo"
    assert [await replay() for _ in sent] == sent


@pytest.mark.asyncio
async def test_상한을_넘는_본문은_가리지_않고_받은_것을_그대로_넘긴다():
    from mcp.server.transport_security import DEFAULT_MAX_REQUEST_BODY_SIZE

    from app.mcp.server import _read_body

    half = b"a" * (DEFAULT_MAX_REQUEST_BODY_SIZE // 2 + 1)
    sent = [{"type": "http.request", "body": half, "more_body": True} for _ in range(3)]
    sent[-1]["more_body"] = False
    pending = iter(sent)

    async def receive():
        return next(pending)

    body, replay = await _read_body(receive)
    assert body is None
    assert [await replay() for _ in sent] == sent


# ============ scope와 aud ============

@pytest.mark.parametrize(
    "claims",
    [
        {"scp": ["mcp:read mcp:write"]},
        {"scp": "mcp:read mcp:write"},
        {"scope": ["mcp:read", "mcp:write"]},
        {"scp": ["MCP:WRITE", "mcp:read"]},
        {"scp": ["mcp:read", "mcp:write:all"]},
    ],
    ids=["scp_한_요소에_둘", "scp가_문자열", "scope가_목록", "대문자", "접두사가_같은_scope"],
)
def test_쓰기_scope가_정확히_없으면_쓰기_도구는_403이다(client, tokens, todo_id, kept, claims):
    headers = {"Authorization": "Bearer " + tokens.make("member-1", "default", aud=[MCP_RESOURCE], **claims)}
    assert Mcp(client, headers).call("delete_todo", {"todo_id": todo_id}).status_code == 403


@pytest.mark.parametrize(
    "aud",
    [MCP_RESOURCE + "/", MCP_RESOURCE.upper(), MCP_RESOURCE + "/mcp", "mcp.example.com", []],
    ids=["끝_슬래시", "대문자", "경로를_더한_주소", "scheme_없음", "빈_목록"],
)
def test_aud가_MCP_resource와_글자_그대로_같지_않으면_401이다(client, tokens, todo_id, kept, aud):
    headers = {"Authorization": "Bearer " + tokens.make("member-1", "default", aud=aud, scp=[READ, WRITE])}
    assert Mcp(client, headers).call("delete_todo", {"todo_id": todo_id}).status_code == 401


def test_aud가_문자열이어도_MCP_resource면_받는다(client, tokens):
    headers = {"Authorization": "Bearer " + tokens.make("member-1", "default", aud=MCP_RESOURCE, scp=[READ])}
    Mcp(client, headers).ok("list_todos")


def test_MCP_토큰으로는_REST에서_쓰지_못한다(client, write_headers):
    assert client.post("/v1/todos", json={"title": "REST"}, headers=write_headers).status_code == 401


def test_다른_발급자의_토큰은_401이다(client, tokens, todo_id, kept):
    headers = {"Authorization": "Bearer " + tokens.make("member-1", "default", aud=[MCP_RESOURCE],
                                                       scp=[READ, WRITE], iss="https://other.example.com/")}
    assert Mcp(client, headers).call("delete_todo", {"todo_id": todo_id}).status_code == 401


# ============ 주인 ============

def test_인자로_다른_주인을_적으면_모르는_인자로_거절하고_아무것도_만들지_않는다(mcp, other):
    refused = other.error("create_todo", {"todo": {"title": "내 것", "owner_id": "member-1"}, "owner_id": "member-1"})
    assert refused["status_code"] == 422
    assert [error["loc"] for error in refused["detail"]] == [["todo", "owner_id"], ["owner_id"]]
    assert mcp.ok("list_todos")["items"] == []
    assert other.ok("list_todos")["items"] == []


def test_바꾸는_인자로_주인을_바꿀_수_없다(mcp, other, todo_id, db):
    refused = mcp.error("update_todo", {"todo_id": todo_id, "changes": {"title": "새 제목", "owner_id": "member-2"}})
    assert [error["loc"] for error in refused["detail"]] == [["changes", "owner_id"]]
    with Session(db) as session:
        kept = session.get(Todo, uuid.UUID(todo_id))
        assert (kept.owner_id, kept.title) == ("member-1", "지키는 할 일")
    assert other.ok("list_todos")["items"] == []


def test_다른_사람의_할_일을_부모로_옮길_수_없다(mcp, other, todo_id):
    mine = other.ok("create_todo", {"todo": {"title": "member-2의 할 일"}})
    refused = other.error("update_todo", {"todo_id": mine["id"], "changes": {"parent_id": todo_id}})
    assert refused["status_code"] in (400, 404)
    assert "parent_id" not in mcp.ok("get_todo", {"todo_id": todo_id})
