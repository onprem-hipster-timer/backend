"""MCP 토큰 인증 (app/core/auth/mcp.py)

- aud에 MCP_RESOURCE가 있는 토큰은 /mcp에서만 받고, 그 밖의 경로의 토큰(aud에 OIDC_AUDIENCE)은 /mcp에서 받지 않는다
- authenticate_mcp는 AuthMiddleware가 검증해 둔 사용자를 쓰고, 없을 때만 MCP 토큰으로 다시 검증한다
- scope는 토큰의 scp(문자열 목록)나 scope(공백으로 나눈 문자열)에서만 읽는다

/mcp에서의 응답은 tests/mcp/에서 확인한다.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import SQLModel

from app.core.auth import oidc_client
from app.core.auth.mcp import authenticate_mcp, resource_metadata_url, token_scopes
from app.db.session import get_db_transactional
from tests.domain.guest.conftest import AUDIENCE, HOOK_AUDIENCE, ISSUER, Tokens, _settings_objects

MCP_RESOURCE = "https://mcp.example.com"
READ = "mcp:read"
WRITE = "mcp:write"


@pytest.fixture
def db():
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
def mcp_on(monkeypatch, db, tokens):
    """OIDC 토큰 검증과 MCP_RESOURCE를 켠다"""
    for obj in _settings_objects():
        monkeypatch.setattr(obj, "OIDC_ENABLED", True)
        monkeypatch.setattr(obj, "OIDC_ISSUER_URL", ISSUER)
        monkeypatch.setattr(obj, "OIDC_AUDIENCE", AUDIENCE)
        monkeypatch.setattr(obj, "MCP_RESOURCE", MCP_RESOURCE)
        monkeypatch.setattr(obj, "RATE_LIMIT_ENABLED", False)

    async def get_jwks():
        return tokens.jwks

    monkeypatch.setattr(oidc_client, "get_jwks", get_jwks)

    def set_setting(name, value):
        for obj in _settings_objects():
            monkeypatch.setattr(obj, name, value)

    return set_setting


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def mcp_token(tokens: Tokens, *scopes: str, sub: str = "member-1", schema_id: str = "default", **claims) -> dict:
    """인증 서버가 MCP 클라이언트에 주는 모양의 토큰 (aud는 목록, scope는 scp 목록)"""
    body = {"aud": [MCP_RESOURCE], "scp": list(scopes), **claims}
    return _bearer(tokens.make(sub, schema_id, email=f"{sub}@example.com", email_verified=True, **body))


# ============ scope 읽기 ============

@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"scp": ["mcp:read", "mcp:write"]}, {"mcp:read", "mcp:write"}),
        ({"scp": []}, set()),
        ({"scope": "mcp:read mcp:write"}, {"mcp:read", "mcp:write"}),
        ({"scope": "  mcp:read   mcp:write "}, {"mcp:read", "mcp:write"}),
        ({"scope": ""}, set()),
        ({"scp": "mcp:read mcp:write"}, set()),
        ({"scp": ["mcp:read", 1]}, set()),
        ({"scp": {"mcp:read": True}}, set()),
        ({"scope": ["mcp:read"]}, set()),
        ({"scp": ["mcp:read"], "scope": "mcp:write"}, {"mcp:read"}),
        ({"scp": "mcp:read", "scope": "mcp:write"}, {"mcp:write"}),
        ({}, set()),
    ],
    ids=[
        "scp_목록", "scp_빈_목록", "scope_문자열", "scope_공백_여럿", "scope_빈_문자열", "scp가_문자열",
        "scp에_문자열_아닌_값", "scp가_객체", "scope가_목록", "scp와_scope가_함께면_scp", "scp가_목록이_아니면_scope",
        "둘_다_없음",
    ],
)
def test_토큰의_scp나_scope_클레임에서_scope를_읽는다(claims, expected):
    assert token_scopes(claims) == expected


# ============ aud로 경로를 가른다 ============

def test_MCP_토큰은_기존_API에서_401이다(mcp_on, tokens):
    from app.main import app

    client = TestClient(app)
    assert client.get("/v1/users/me", headers=mcp_token(tokens, READ, WRITE)).status_code == 401
    assert client.get("/v1/users/me", headers=tokens.member()).status_code == 200


def test_OIDC_AUDIENCE를_함께_담은_MCP_토큰도_기존_API에서_401이다(mcp_on, tokens):
    from app.main import app

    headers = mcp_token(tokens, READ, WRITE, aud=[AUDIENCE, MCP_RESOURCE])
    assert TestClient(app).get("/v1/users/me", headers=headers).status_code == 401


def test_OIDC_AUDIENCE가_비어_있어도_MCP_토큰은_기존_API에서_401이다(mcp_on, tokens):
    from app.main import app

    mcp_on("OIDC_AUDIENCE", "")
    client = TestClient(app)
    assert client.get("/v1/users/me", headers=mcp_token(tokens, READ, WRITE)).status_code == 401
    assert client.get("/v1/users/me", headers=tokens.member()).status_code == 200


def test_MCP를_끄면_aud에_MCP_resource를_함께_담은_토큰도_기존_API에서_그대로_받는다(mcp_on, tokens):
    from app.main import app

    mcp_on("MCP_RESOURCE", "")
    headers = mcp_token(tokens, READ, aud=[AUDIENCE, MCP_RESOURCE])
    assert TestClient(app).get("/v1/users/me", headers=headers).status_code == 200


def test_MCP_토큰은_훅_경로에서_aud를_보는_검사를_그대로_거친다(mcp_on, tokens):
    """aud를 경로가 직접 보는 훅 경로의 판정은 바뀌지 않는다 (aud에 훅 대상이 없어 403)"""
    from app.main import app

    mcp_on("GUEST_ENABLED", True)
    mcp_on("KRATOS_HOOK_JWT_AUDIENCE", HOOK_AUDIENCE)
    r = TestClient(app).post(
        "/internal/kratos/hooks/login", json={"identity_id": "m"}, headers=mcp_token(tokens, READ, WRITE)
    )
    assert r.status_code == 403


# ============ 보호 리소스 메타데이터 주소 ============

@pytest.mark.parametrize(
    ("audience", "url"),
    [
        ("https://mcp.example.com", "https://mcp.example.com/.well-known/oauth-protected-resource"),
        ("https://example.com/mcp", "https://example.com/.well-known/oauth-protected-resource/mcp"),
        ("http://127.0.0.1:8000/a/mcp", "http://127.0.0.1:8000/.well-known/oauth-protected-resource/a/mcp"),
    ],
)
def test_메타데이터_주소는_MCP_resource의_호스트와_경로_사이에_well_known_경로를_넣은_것이다(mcp_on, audience, url):
    mcp_on("MCP_RESOURCE", audience)
    assert resource_metadata_url() == url


def test_기존_API의_쓰기는_앱_토큰으로_그대로_된다(mcp_on, tokens):
    from app.main import app

    client = TestClient(app)
    r = client.post("/v1/tags/groups", json={"name": "그룹", "color": "#FF5733"}, headers=tokens.member())
    assert r.status_code == 201


# ============ 앱의 모든 경로 ============

def _dependency_calls(dependant) -> set:
    calls = set()
    for dep in dependant.dependencies:
        calls.add(dep.call)
        calls |= _dependency_calls(dep)
    return calls


def _routes(application: FastAPI):
    """앱의 모든 HTTP·WebSocket 경로 (포함한 라우터의 의존성까지 합친 경로)"""
    from fastapi.routing import APIRoute, APIWebSocketRoute, iter_route_contexts

    return [
        rc for rc in iter_route_contexts(application.routes)
        if isinstance(rc.original_route, (APIRoute, APIWebSocketRoute))
    ]


def test_쓰기_세션을_받는_모든_경로는_쓰기_권한_확인을_거친다():
    """get_db_transactional은 require_write_permission에 의존하므로 쓰기 세션을 받는 경로는 모두 그 확인을 거친다"""
    from app.db.session import get_db_committing, require_write_permission
    from app.main import app

    writers = 0
    for route in _routes(app):
        calls = _dependency_calls(route.dependant)
        if calls & {get_db_transactional, get_db_committing}:
            writers += 1
            assert require_write_permission in calls, route.path
    assert writers > 0


# ============ /mcp 요청의 사용자 (authenticate_mcp) ============

def _connection(user=None, headers: dict | None = None):
    from starlette.requests import HTTPConnection

    raw = [(name.lower().encode(), value.encode()) for name, value in (headers or {}).items()]
    return HTTPConnection({"type": "http", "path": "/mcp", "headers": raw, "state": {"current_user": user}})


@pytest.fixture
def verify_calls(monkeypatch):
    calls = []
    original = oidc_client.verify_token

    async def counting(token, policy=None):
        calls.append(policy)
        return await original(token, policy)

    monkeypatch.setattr(oidc_client, "verify_token", counting)
    return calls


@pytest.mark.asyncio
async def test_미들웨어가_검증해_둔_사용자가_있으면_토큰을_다시_검증하지_않고_그_사용자다(mcp_on, verify_calls):
    from app.core.auth.model import CurrentUser

    user = CurrentUser.from_claims({"sub": "member-7", "schema_id": "default", "aud": [MCP_RESOURCE]})
    assert await authenticate_mcp(_connection(user, {"Authorization": "Bearer not-a-jwt"})) is user
    assert verify_calls == []


@pytest.mark.asyncio
async def test_미들웨어가_검증해_둔_게스트는_403이다(mcp_on):
    from fastapi import HTTPException

    from app.core.auth.model import CurrentUser

    guest = CurrentUser.from_claims({"sub": "guest-1", "schema_id": "guest", "aud": [MCP_RESOURCE]})
    with pytest.raises(HTTPException) as e:
        await authenticate_mcp(_connection(guest))
    assert e.value.status_code == 403


@pytest.mark.asyncio
async def test_미들웨어가_검증해_둔_사용자의_aud에_MCP_resource가_없으면_토큰을_다시_검증해_401이다(mcp_on, tokens, verify_calls):
    from fastapi import HTTPException

    from app.core.auth.model import CurrentUser

    user = CurrentUser.from_claims({"sub": "member-7", "schema_id": "default", "aud": [AUDIENCE]})
    with pytest.raises(HTTPException) as e:
        await authenticate_mcp(_connection(user, tokens.member("member-7")))
    assert e.value.status_code == 401
    assert len(verify_calls) == 1


@pytest.mark.asyncio
async def test_검증해_둔_사용자가_없으면_MCP_resource를_aud로_요구해_다시_검증한다(mcp_on, tokens, verify_calls):
    from app.core.auth.audience import AudiencePolicy

    user = await authenticate_mcp(_connection(None, mcp_token(tokens, READ, sub="member-7")))
    assert user.sub == "member-7"
    assert verify_calls == [AudiencePolicy(required=MCP_RESOURCE)]


@pytest.mark.asyncio
async def test_OIDC를_끄면_토큰_없이_mock_사용자다(mcp_on):
    mcp_on("OIDC_ENABLED", False)
    assert (await authenticate_mcp(_connection())).sub == "test-user-id"
