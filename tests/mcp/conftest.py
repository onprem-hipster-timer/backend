"""MCP 서버 시험 도구

실제 앱(app.main)에 ES256 토큰으로 요청한다. MCP 토큰은 인증 서버가 MCP 클라이언트에 주는 모양(aud 목록, scp 목록)이다.
"""
import copy
import itertools
import re
import uuid
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from app.core.auth import oidc_client
from tests.domain.guest.conftest import AUDIENCE, ISSUER, Tokens, _settings_objects

MCP_RESOURCE = "https://mcp.example.com"
READ = "mcp:read"
WRITE = "mcp:write"
VISIBILITY = "mcp:visibility"
METADATA = "https://mcp.example.com/.well-known/oauth-protected-resource"
WRITE_CHALLENGE = f'Bearer error="insufficient_scope", scope="mcp:read mcp:write", resource_metadata="{METADATA}"'
VISIBILITY_CHALLENGE = (
    f'Bearer error="insufficient_scope", scope="mcp:read mcp:visibility", resource_metadata="{METADATA}"'
)
READ_CHALLENGE = f'Bearer error="insufficient_scope", scope="mcp:read", resource_metadata="{METADATA}"'
MISSING_CHALLENGE = f'Bearer scope="mcp:read mcp:write mcp:visibility", resource_metadata="{METADATA}"'
INVALID_CHALLENGE = (
    f'Bearer error="invalid_token", scope="mcp:read mcp:write mcp:visibility", resource_metadata="{METADATA}"'
)


def without_description(header: str) -> str:
    """scope가 모자란 403의 WWW-Authenticate에서 error_description을 뺀 것. 있어야 한다 (내용은 tests/mcp/test_scope_description.py)"""
    rest, removed = re.subn(r' error_description="[^"]+",', "", header)
    assert removed == 1, header
    return rest


START = "2024-01-01T10:00:00Z"
END = "2024-01-01T12:00:00Z"
RANGE = {"start_date": "2024-01-01T00:00:00Z", "end_date": "2024-01-31T23:59:59Z"}
MEETING = {"title": "회식", "start_date": "2024-01-08", "end_date": "2024-01-12", "timezone": "Asia/Seoul", "mode": "daily"}
MISSING = str(uuid.UUID(int=1))

MODERN = "2026-07-28"
LEGACY = "2025-11-25"
ACCEPT = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def db():
    """앱의 세션이 쓰는 엔진을 시험용 DB로 바꾼다"""
    from app.db.session import _session_manager
    from tests.conftest import _create_test_engine

    engine = _create_test_engine()
    original = _session_manager.engine
    _session_manager.engine = engine
    SQLModel.metadata.create_all(engine)
    try:
        yield engine
    finally:
        _session_manager.engine = original
        SQLModel.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture
def tokens():
    return Tokens()


@pytest.fixture
def mcp_resource():
    """MCP_RESOURCE. 시험이 같은 이름으로 parametrize하면 그 값으로 MCP 서버를 띄운다"""
    return MCP_RESOURCE


@pytest.fixture
def mcp_on(monkeypatch, db, tokens, mcp_resource):
    """OIDC 토큰 검증과 MCP_RESOURCE를 켠다. 설정을 바꾸는 함수를 돌려준다"""
    def set_setting(name, value):
        for obj in _settings_objects():
            monkeypatch.setattr(obj, name, value)

    set_setting("OIDC_ENABLED", True)
    set_setting("OIDC_ISSUER_URL", ISSUER)
    set_setting("OIDC_AUDIENCE", AUDIENCE)
    set_setting("MCP_RESOURCE", mcp_resource)
    set_setting("RATE_LIMIT_ENABLED", False)

    async def get_jwks():
        return tokens.jwks

    monkeypatch.setattr(oidc_client, "get_jwks", get_jwks)
    return set_setting


def mcp_token(tokens: Tokens, *scopes: str, sub: str = "member-1", schema_id: str = "default", **claims) -> dict:
    """인증 서버가 MCP 클라이언트에 주는 모양의 토큰 헤더"""
    body = {"aud": [MCP_RESOURCE], "scp": list(scopes), **claims}
    token = tokens.make(sub, schema_id, email=f"{sub}@example.com", email_verified=True, **body)
    return {"Authorization": f"Bearer {token}"}


class Mcp:
    """한 사용자의 MCP 클라이언트. 2026-07-28 요청(기본)과 그 전 판(initialize 뒤 요청)을 보낸다"""

    def __init__(self, client: TestClient, headers: dict, version: str = MODERN):
        self.client = client
        self.headers = headers
        self.version = version
        self._ids = itertools.count(1)

    def post(self, method: str, params: dict | None = None, *, headers: dict | None = None):
        """JSON-RPC 요청 하나를 보내고 HTTP 응답을 돌려준다"""
        params = dict(params or {})
        sent = {**ACCEPT, **self.headers, "MCP-Protocol-Version": self.version}
        if self.version == MODERN:
            params["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": MODERN,
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "test", "version": "1"},
            }
            sent["Mcp-Method"] = method
            if method == "tools/call":
                sent["Mcp-Name"] = params["name"]
        sent |= headers or {}
        return self.client.post("/mcp", headers=sent, json={"jsonrpc": "2.0", "id": next(self._ids), "method": method,
                                                            "params": params})

    def initialize(self):
        """그 전 판의 핸드셰이크 (stateless라 세션 id가 없다)"""
        return self.client.post("/mcp", headers={**ACCEPT, **self.headers}, json={
            "jsonrpc": "2.0", "id": next(self._ids), "method": "initialize",
            "params": {"protocolVersion": LEGACY, "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
        })

    def call(self, name: str, arguments: dict | None = None):
        """tools/call의 HTTP 응답"""
        return self.post("tools/call", {"name": name, "arguments": arguments or {}})

    def result(self, name: str, arguments: dict | None = None) -> dict:
        """도구 결과(result). HTTP 200과 JSON-RPC 결과를 확인한다"""
        r = self.call(name, arguments)
        assert r.status_code == 200, r.text
        body = r.json()
        assert "result" in body, body
        return body["result"]

    def ok(self, name: str, arguments: dict | None = None):
        """오류가 아닌 도구 결과의 structuredContent"""
        result = self.result(name, arguments)
        assert not result.get("isError"), result
        return result["structuredContent"]

    def error(self, name: str, arguments: dict | None = None) -> dict:
        """오류 결과(isError)의 내용 {"status_code", "detail"}"""
        import json

        result = self.result(name, arguments)
        assert result.get("isError") is True, result
        return json.loads(result["content"][0]["text"])


def reset_tool_definitions() -> None:
    """도구나 REST 경로를 더하거나 뺀 뒤 부른다. 도구 정의는 앱의 OpenAPI 문서로 만들어 앱마다 한 번 만든다"""
    from app.main import app
    from app.mcp import server

    app.openapi_schema = None
    server._tools.cache_clear()


def openapi_with(change) -> dict:
    """앱의 OpenAPI 문서를 복사해 change로 바꾼 것"""
    from app.main import app

    openapi = copy.deepcopy(app.openapi())
    change(openapi)
    return openapi


@contextmanager
def started(monkeypatch):
    """MCP 서버를 돌린 앱의 시험 클라이언트. 앱의 lifespan 가운데 MCP 서버(app/mcp/server.py run)만 돌린다

    MCP_RESOURCE가 비어 있으면 기동할 때 MCP 서버를 돌리지 않으므로 그 설정은 기동 전에 바꾼다
    """
    from app.main import app
    from app.mcp import server

    monkeypatch.setattr(app.router, "lifespan_context", lambda _: server.run())
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def client(mcp_on, monkeypatch):
    with started(monkeypatch) as client:
        yield client


@pytest.fixture
def mcp(client, tokens):
    """읽기·쓰기·공개 범위 scope가 있는 member-1"""
    return Mcp(client, mcp_token(tokens, READ, WRITE, VISIBILITY))


@pytest.fixture
def reader(client, tokens):
    """읽기 scope만 있는 member-1"""
    return Mcp(client, mcp_token(tokens, READ))


@pytest.fixture
def other(client, tokens):
    """읽기·쓰기·공개 범위 scope가 있는 다른 회원 member-2"""
    return Mcp(client, mcp_token(tokens, READ, WRITE, VISIBILITY, sub="member-2"))


@pytest.fixture
def items(mcp):
    """member-1의 일정 하나, 할 일 하나, 미팅 하나"""
    schedule = mcp.ok("create_schedule", {"schedule": {"title": "회의", "start_time": START, "end_time": END}})
    todo = mcp.ok("create_todo", {"todo": {"title": "할 일"}})
    meeting = mcp.ok("create_meeting", {"meeting": MEETING})
    return {"schedule": schedule["id"], "todo": todo["id"], "meeting": meeting["id"]}


@pytest.fixture
def rest(client, tokens):
    """같은 사용자(member-1)의 앱 토큰으로 REST를 부른다. get은 200을 확인한 본문, get_response는 응답 그대로다"""
    headers = tokens.member("member-1")

    class Rest:
        def get_response(self, path, **params):
            return client.get(path, params=params, headers=headers)

        def get(self, path, **params):
            r = self.get_response(path, **params)
            assert r.status_code == 200, r.text
            return r.json()

        def post(self, path, body, **params):
            return client.post(path, json=body, params=params, headers=headers)

        def patch(self, path, body, **params):
            return client.patch(path, json=body, params=params, headers=headers)

        def delete(self, path, **params):
            return client.delete(path, params=params, headers=headers)

        def put(self, path, body):
            return client.put(path, json=body, headers=headers)

    return Rest()
