"""도구가 부르는 REST 요청 (app/mcp/common/tool.py)

- 도구의 사용자는 /mcp에서 검증한 사용자이고, 요청 상태로만 넘어간다. 바깥 요청의 헤더나 쿼리로는 그 사용자가 되지 않는다
- 도구 하나의 호출에서 토큰은 /mcp에서만 검증한다
- REST의 오류(입력 검증, 없는 리소스, 서비스 예외, 처리하지 못한 예외)는 그 상태 코드와 내용의 isError 결과다
- 경로 자리의 인자는 그 자리에만 들어간다
"""
import uuid

import pytest
from fastapi import Depends
from starlette.requests import Request

from app.core.auth import get_current_user_synced, oidc_client
from app.core.auth.audience import AudiencePolicy
from app.core.auth.mcp import MCP_TOOL_USER, mcp_tool_user
from app.main import app
from app.mcp.common.tool import McpTool
from app.mcp.registry import TOOLS
from tests.mcp.conftest import MCP_RESOURCE, READ, WRITE, Mcp, mcp_token


# ============ 사용자 ============

@pytest.mark.parametrize(
    "request_parts",
    [
        {"headers": {MCP_TOOL_USER: "member-1"}},
        {"headers": {"mcp-tool-user": "member-1"}},
        {"params": {MCP_TOOL_USER: "member-1"}},
    ],
    ids=["헤더", "하이픈_헤더", "쿼리"],
)
def test_헤더나_쿼리에_도구_사용자를_적은_REST_요청은_토큰_없는_요청이다(client, request_parts):
    assert client.get("/v1/todos", **request_parts).status_code == 401


def test_MCP_토큰에_도구_사용자를_적어도_REST에서는_401이다(client, tokens):
    headers = {**mcp_token(tokens, READ, WRITE), MCP_TOOL_USER: "member-1"}
    assert client.post("/v1/todos", json={"title": "REST"}, headers=headers).status_code == 401


def test_도구_사용자는_요청_상태에서만_읽는다():
    scope = {
        "type": "http", "method": "GET", "path": "/v1/todos",
        "headers": [(MCP_TOOL_USER.encode(), b"member-1")], "query_string": f"{MCP_TOOL_USER}=member-1".encode(),
    }
    assert mcp_tool_user(Request(scope)) is None
    assert mcp_tool_user(Request({**scope, "state": {MCP_TOOL_USER: "user"}})) == "user"


def test_도구_호출의_토큰은_mcp에서만_검증한다(mcp, monkeypatch):
    calls = []
    original = oidc_client.verify_token

    async def counting(token, policy=None):
        calls.append(policy)
        return await original(token, policy)

    monkeypatch.setattr(oidc_client, "verify_token", counting)
    mcp.ok("create_todo", {"todo": {"title": "한 번"}})
    # /mcp의 AuthMiddleware 한 번. /mcp의 인증(authenticate_mcp)은 그 사용자를 쓴다
    assert calls == [AudiencePolicy(required=MCP_RESOURCE)]


def test_도구로_만든_것은_그_MCP_토큰의_사용자의_것이다(mcp, client, tokens):
    created = mcp.ok("create_todo", {"todo": {"title": "내 것"}})
    assert client.get(f"/v1/todos/{created['id']}", headers=tokens.member("member-1")).status_code == 200
    assert client.get(f"/v1/todos/{created['id']}", headers=tokens.member("member-2")).status_code == 404


# ============ REST의 오류 ============

@pytest.fixture
def extra_tool():
    """시험용 도구를 잠시 더한다. 함수는 McpTool의 인자를 받는다"""
    added = []

    def add(name: str, **fields) -> None:
        TOOLS[name] = McpTool(name=name, title="x", description="x", **fields)
        added.append(name)

    yield add
    for name in added:
        del TOOLS[name]


@pytest.fixture
def extra_route():
    """시험용 REST 경로를 잠시 더한다"""
    count = len(app.router.routes)

    def add(path: str, endpoint, method: str = "GET") -> None:
        app.router.add_api_route(path, endpoint, methods=[method], dependencies=[Depends(get_current_user_synced)])
        # 도구는 앱의 OpenAPI 문서에서 인자를 읽는다
        app.openapi_schema = None

    yield add
    del app.router.routes[count:]
    app.openapi_schema = None


def test_REST의_입력_검증_오류는_REST와_같은_상태와_내용이다(mcp, client, tokens, extra_tool):
    extra_tool("get_todo_by_text", arguments={"todo_id": None, "timezone": None}, method="GET", path="/v1/todos/{todo_id}")
    expected = client.get("/v1/todos/not-a-uuid", headers=tokens.member("member-1"))
    assert expected.status_code == 422
    refused = mcp.error("get_todo_by_text", {"todo_id": "not-a-uuid"})
    assert refused == {"status_code": 422, "detail": expected.json()["detail"]}


@pytest.mark.parametrize("todo_id", ["x/../../users/me", "a/b", "?scope=all", "%2F"])
def test_경로_자리의_인자는_그_자리에만_들어간다(mcp, extra_tool, todo_id):
    extra_tool("get_todo_by_text", arguments={"todo_id": None, "timezone": None}, method="GET", path="/v1/todos/{todo_id}")
    refused = mcp.error("get_todo_by_text", {"todo_id": todo_id})
    assert refused["status_code"] == 422
    assert [error["loc"] for error in refused["detail"]] == [["path", "todo_id"]]


def test_없는_리소스는_REST와_같은_상태와_내용이다(mcp, client, tokens):
    missing = str(uuid.UUID(int=1))
    expected = client.get(f"/v1/todos/{missing}", headers=tokens.member("member-1"))
    assert expected.status_code == 404
    assert mcp.error("get_todo", {"todo_id": missing}) == {"status_code": 404, "detail": expected.json()["message"]}


def test_도구의_REST_요청은_바깥_요청의_헤더와_클라이언트_주소를_쓰고_토큰과_본문_헤더는_넘기지_않는다(
        mcp, client, extra_tool, extra_route,
):
    seen = {}

    def echo(request: Request):
        seen.update(headers=request.headers.raw, client=request.client, path=request.scope["path"])
        return {}

    extra_route("/v1/test-only/echo", echo)
    extra_tool("echo", arguments={}, method="GET", path="/v1/test-only/echo")
    mcp.ok("echo")

    sent = {name.lower().encode(): value.encode() for name, value in mcp.headers.items()}
    assert b"authorization" in sent
    names = [name for name, _ in seen["headers"]]
    assert b"authorization" not in names
    assert names.count(b"content-length") == 1 and dict(seen["headers"])[b"content-length"] == b"0"
    assert b"content-type" not in names
    assert b"user-agent" in names and dict(seen["headers"])[b"user-agent"] == b"testclient"
    assert b"mcp-method" in names
    assert seen["client"] == ("testclient", 50000)
    assert seen["path"] == "/v1/test-only/echo"


def test_REST가_처리하지_못한_예외는_REST와_같은_500_오류_결과다(mcp, client, tokens, extra_tool, extra_route):
    def broken():
        raise RuntimeError("시험용 오류")

    extra_route("/v1/test-only/broken", broken)
    extra_tool("broken", arguments={}, method="GET", path="/v1/test-only/broken")
    expected = client.get("/v1/test-only/broken", headers=tokens.member("member-1"))
    assert expected.status_code == 500
    assert mcp.error("broken") == {"status_code": 500, "detail": expected.json()["message"]}
    # 같은 연결에서 다음 도구도 된다
    mcp.ok("list_todos")


def test_쓰기_scope가_없으면_쓰기_도구는_REST에_닿기_전에_403이다(client, tokens, monkeypatch):
    import app.mcp.common.tool as tool

    sent = []

    async def recording(connection, entry, args):
        sent.append(entry.name)
        raise AssertionError("REST 요청을 보냈다")

    monkeypatch.setattr(tool, "_send", recording)
    r = Mcp(client, mcp_token(tokens, READ)).call("create_todo", {"todo": {"title": "x"}})
    assert r.status_code == 403
    assert 'error="insufficient_scope"' in r.headers["WWW-Authenticate"]
    assert sent == []
