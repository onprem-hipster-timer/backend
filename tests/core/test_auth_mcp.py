"""MCP 토큰 인증 (app/core/auth/mcp.py)

- aud에 MCP_AUDIENCE가 있는 토큰은 MCP 경로에서만 받고, 그 밖의 경로의 토큰(aud에 OIDC_AUDIENCE)은 MCP 경로에서 받지 않는다
- MCP 경로는 읽기 scope가 있어야 하고, 쓰기 세션(get_db_transactional, CommittingSession)은 쓰기 scope까지 있어야 한다
- scope는 토큰의 scp(문자열 목록)나 scope(공백으로 나눈 문자열)에서만 읽는다

MCP 경로는 이 파일의 시험용 라우터(McpRoute)로 확인한다.
"""
import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel

import app.core.config as app_config
from app.core.auth import AuthMiddleware, oidc_client
from app.core.auth.mcp import McpRoute, get_mcp_user, is_mcp_route, resource_metadata_url, token_scopes
from app.db.session import CommittingSession, get_db, get_db_transactional
from tests.domain.guest.conftest import AUDIENCE, HOOK_AUDIENCE, ISSUER, Tokens, _settings_objects

MCP_AUDIENCE = "https://mcp.example.com"
READ = "mcp:read"
WRITE = "mcp:write"
METADATA = "https://mcp.example.com/.well-known/oauth-protected-resource"
WRITE_CHALLENGE = f'Bearer error="insufficient_scope", scope="mcp:read mcp:write", resource_metadata="{METADATA}"'
READ_CHALLENGE = f'Bearer error="insufficient_scope", scope="mcp:read", resource_metadata="{METADATA}"'
MISSING_CHALLENGE = f'Bearer scope="mcp:read mcp:write", resource_metadata="{METADATA}"'
INVALID_CHALLENGE = f'Bearer error="invalid_token", scope="mcp:read mcp:write", resource_metadata="{METADATA}"'


# ============ 시험용 MCP 라우터 ============

def _probe_app(ran: list[str]) -> FastAPI:
    """MCP 경로 몇 개와 MCP가 아닌 경로를 단 앱. 본문이 실행된 경로 이름을 ran에 남긴다

    MCP 라우터는 앱에 바로 넣지 않고 다른 라우터에 접두사를 붙여 넣는다 (포함 단계를 거쳐도 MCP 경로다)
    """
    mcp = APIRouter(route_class=McpRoute)

    @mcp.get("/whoami")
    def whoami(user=Depends(get_mcp_user), session: Session = Depends(get_db)):
        ran.append("whoami")
        return {"sub": user.sub}

    @mcp.post("/write")
    def write(user=Depends(get_mcp_user), session: Session = Depends(get_db_transactional)):
        ran.append("write")
        return {"sub": user.sub}

    @mcp.post("/commit")
    def commit(user=Depends(get_mcp_user), session: Session = CommittingSession):
        ran.append("commit")
        return {"sub": user.sub}

    @mcp.post("/session-first")
    def session_first(session: Session = Depends(get_db_transactional), user=Depends(get_mcp_user)):
        ran.append("session-first")
        return {"sub": user.sub}

    @mcp.post("/no-user")
    def no_user(session: Session = Depends(get_db_transactional)):
        ran.append("no-user")
        return {}

    @mcp.get("/no-user")
    def no_user_read(session: Session = Depends(get_db)):
        ran.append("no-user-read")
        return {}

    other = APIRouter()

    @other.post("/other/write")
    def other_write(session: Session = Depends(get_db_transactional)):
        ran.append("other-write")
        return {}

    @other.get("/other/mcp-user")
    def other_mcp_user(user=Depends(get_mcp_user)):
        return {"sub": user.sub}

    @other.post("/mcp/plain-write")
    def plain_write(session: Session = Depends(get_db_transactional)):
        ran.append("plain-write")
        return {}

    outer = APIRouter()
    outer.include_router(mcp, prefix="/mcp")

    probe = FastAPI()
    probe.add_middleware(AuthMiddleware)
    probe.include_router(outer)
    probe.include_router(other)
    return probe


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
    """OIDC 토큰 검증과 MCP_AUDIENCE를 켠다"""
    for obj in _settings_objects():
        monkeypatch.setattr(obj, "OIDC_ENABLED", True)
        monkeypatch.setattr(obj, "OIDC_ISSUER_URL", ISSUER)
        monkeypatch.setattr(obj, "OIDC_AUDIENCE", AUDIENCE)
        monkeypatch.setattr(obj, "MCP_AUDIENCE", MCP_AUDIENCE)
        monkeypatch.setattr(obj, "RATE_LIMIT_ENABLED", False)

    async def get_jwks():
        return tokens.jwks

    monkeypatch.setattr(oidc_client, "get_jwks", get_jwks)

    def set_setting(name, value):
        for obj in _settings_objects():
            monkeypatch.setattr(obj, name, value)

    return set_setting


@pytest.fixture
def ran():
    return []


@pytest.fixture
def probe(mcp_on, ran):
    return TestClient(_probe_app(ran), raise_server_exceptions=False)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def mcp_token(tokens: Tokens, *scopes: str, sub: str = "member-1", schema_id: str = "default", **claims) -> dict:
    """인증 서버가 MCP 클라이언트에 주는 모양의 토큰 (aud는 목록, scope는 scp 목록)"""
    body = {"aud": [MCP_AUDIENCE], "scp": list(scopes), **claims}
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

    headers = mcp_token(tokens, READ, WRITE, aud=[AUDIENCE, MCP_AUDIENCE])
    assert TestClient(app).get("/v1/users/me", headers=headers).status_code == 401


def test_OIDC_AUDIENCE가_비어_있어도_MCP_토큰은_기존_API에서_401이다(mcp_on, tokens):
    from app.main import app

    mcp_on("OIDC_AUDIENCE", "")
    client = TestClient(app)
    assert client.get("/v1/users/me", headers=mcp_token(tokens, READ, WRITE)).status_code == 401
    assert client.get("/v1/users/me", headers=tokens.member()).status_code == 200


def test_MCP를_끄면_MCP_aud를_함께_담은_토큰도_기존_API에서_그대로_받는다(mcp_on, tokens):
    from app.main import app

    mcp_on("MCP_AUDIENCE", "")
    headers = mcp_token(tokens, READ, aud=[AUDIENCE, MCP_AUDIENCE])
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


def test_기존_API_토큰은_MCP_경로에서_401이다(probe, tokens, ran):
    r = probe.get("/mcp/whoami", headers=tokens.member())
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE
    assert ran == []


def test_MCP_토큰은_MCP_경로에서_회원으로_통과한다(probe, tokens, ran):
    r = probe.get("/mcp/whoami", headers=mcp_token(tokens, READ, sub="member-7"))
    assert r.status_code == 200
    assert r.json() == {"sub": "member-7"}


def test_aud_목록에_다른_값이_함께_있어도_MCP_aud가_있으면_MCP_경로에서_통과한다(probe, tokens):
    headers = mcp_token(tokens, READ, aud=["other", MCP_AUDIENCE])
    assert probe.get("/mcp/whoami", headers=headers).status_code == 200


def test_MCP_경로에_토큰_없이_오면_401과_Bearer_요구다(probe, ran):
    r = probe.get("/mcp/whoami")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == MISSING_CHALLENGE
    assert ran == []


@pytest.mark.parametrize("authorization", ["Bearer not-a-jwt", "Basic dXNlcjpwYXNz", "Bearer"])
def test_MCP_경로에_토큰_모양이_아닌_값이_오면_401이다(probe, authorization):
    assert probe.get("/mcp/whoami", headers={"Authorization": authorization}).status_code == 401


def test_만료된_MCP_토큰은_401이다(probe, tokens):
    now = int(time.time())
    headers = mcp_token(tokens, READ, WRITE, iat=now - 600, nbf=now - 600, exp=now - 60)
    r = probe.get("/mcp/whoami", headers=headers)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


def test_다른_키로_서명한_MCP_토큰은_401이다(probe):
    assert probe.get("/mcp/whoami", headers=mcp_token(Tokens(), READ, WRITE)).status_code == 401


def test_게스트의_MCP_토큰은_403이다(probe, tokens, ran):
    r = probe.get("/mcp/whoami", headers=mcp_token(tokens, READ, WRITE, sub="guest-1", schema_id="guest"))
    assert r.status_code == 403
    assert ran == []


def test_schema_id가_없는_MCP_토큰은_401이다(probe, tokens):
    body = {"aud": [MCP_AUDIENCE], "scp": [READ, WRITE]}
    headers = _bearer(tokens.make("member-1", None, **body))
    assert probe.get("/mcp/whoami", headers=headers).status_code == 401


def test_MCP를_끄면_MCP_경로는_404다(probe, tokens, mcp_on, ran):
    mcp_on("MCP_AUDIENCE", "")
    assert probe.get("/mcp/whoami", headers=mcp_token(tokens, READ, WRITE)).status_code == 404
    assert probe.post("/mcp/write", headers=mcp_token(tokens, READ, WRITE)).status_code == 404
    assert probe.post("/mcp/session-first", headers=mcp_token(tokens, READ, WRITE)).status_code == 404
    assert ran == []


def test_MCP가_아닌_경로에서_get_mcp_user를_쓰면_오류다(probe, tokens):
    assert probe.get("/other/mcp-user", headers=mcp_token(tokens, READ, WRITE)).status_code == 500


def test_MCP_경로는_McpRoute로_만든_경로다():
    from types import SimpleNamespace

    from fastapi.routing import APIRoute

    def endpoint():
        return {}

    assert is_mcp_route(SimpleNamespace(scope={"route": McpRoute("/x", endpoint)}))
    assert not is_mcp_route(SimpleNamespace(scope={"route": APIRoute("/mcp/x", endpoint)}))
    assert not is_mcp_route(SimpleNamespace(scope={}))


def test_McpRoute는_get_mcp_user를_선언하지_않은_경로도_MCP_토큰으로_인증한다(probe, tokens, ran):
    assert probe.get("/mcp/no-user").status_code == 401
    assert probe.get("/mcp/no-user", headers=tokens.member()).status_code == 401
    assert probe.get("/mcp/no-user", headers=mcp_token(tokens, WRITE)).status_code == 403
    assert probe.get("/mcp/no-user", headers=mcp_token(tokens, READ)).status_code == 200
    assert ran == ["no-user-read"]


# ============ 읽기 scope ============

def test_읽기_scope가_없으면_403과_읽기_scope를_요구한다(probe, tokens, ran):
    r = probe.get("/mcp/whoami", headers=mcp_token(tokens, WRITE))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == READ_CHALLENGE
    assert ran == []


def test_scope가_하나도_없으면_403이다(probe, tokens):
    assert probe.get("/mcp/whoami", headers=mcp_token(tokens)).status_code == 403


def test_RFC_9068의_scope_문자열도_읽는다(probe, tokens):
    body = {"aud": [MCP_AUDIENCE], "scope": "mcp:read mcp:write"}
    headers = _bearer(tokens.make("member-1", "default", **body))
    assert probe.post("/mcp/write", headers=headers).status_code == 200


def test_scope_이름은_설정을_따른다(probe, tokens, mcp_on):
    mcp_on("MCP_READ_SCOPE", "calendar.read")
    mcp_on("MCP_WRITE_SCOPE", "calendar.write")
    r = probe.get("/mcp/whoami", headers=mcp_token(tokens, READ, WRITE))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == (
        f'Bearer error="insufficient_scope", scope="calendar.read", resource_metadata="{METADATA}"'
    )
    assert probe.get("/mcp/whoami", headers=mcp_token(tokens, "calendar.read")).status_code == 200


# ============ 데이터를 바꾸는 요청을 가리는 경로 (McpRoute.writes) ============

class _WritingRoute(McpRoute):
    async def writes(self, connection) -> bool:
        return connection.query_params.get("write") == "1"


@pytest.fixture
def writing_probe(mcp_on, ran):
    router = APIRouter(route_class=_WritingRoute)

    @router.get("/mcp/declared")
    def declared(session: Session = Depends(get_db)):
        ran.append("declared")
        return {}

    application = FastAPI()
    application.include_router(router)
    return TestClient(application, raise_server_exceptions=False)


@pytest.mark.parametrize("scopes", [(), (READ,), (WRITE,)])
def test_데이터를_바꾸는_요청은_scope가_모자라면_읽기와_쓰기_scope를_한_번에_요구한다(writing_probe, tokens, ran, scopes):
    r = writing_probe.get("/mcp/declared?write=1", headers=mcp_token(tokens, *scopes))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == WRITE_CHALLENGE
    assert ran == []


def test_데이터를_바꾸지_않는_요청은_읽기_scope만_요구한다(writing_probe, tokens, ran):
    r = writing_probe.get("/mcp/declared", headers=mcp_token(tokens))
    assert r.headers["WWW-Authenticate"] == READ_CHALLENGE
    assert writing_probe.get("/mcp/declared", headers=mcp_token(tokens, READ)).status_code == 200
    assert writing_probe.get("/mcp/declared?write=1", headers=mcp_token(tokens, READ, WRITE)).status_code == 200
    assert ran == ["declared", "declared"]


def test_데이터를_바꾸는지는_토큰을_검증한_뒤에만_본다(writing_probe, tokens, monkeypatch):
    seen = []

    async def writes(self, connection):
        seen.append(connection.url.path)
        return True

    monkeypatch.setattr(_WritingRoute, "writes", writes)
    assert writing_probe.get("/mcp/declared").status_code == 401
    assert writing_probe.get("/mcp/declared", headers=tokens.member()).status_code == 401
    assert seen == []


# ============ 보호 리소스 메타데이터 주소 ============

@pytest.mark.parametrize(
    ("audience", "url"),
    [
        ("https://mcp.example.com", "https://mcp.example.com/.well-known/oauth-protected-resource"),
        ("https://mcp.example.com/", "https://mcp.example.com/.well-known/oauth-protected-resource"),
        ("https://example.com/mcp", "https://example.com/.well-known/oauth-protected-resource/mcp"),
        ("http://127.0.0.1:8000/a/mcp/", "http://127.0.0.1:8000/.well-known/oauth-protected-resource/a/mcp"),
    ],
)
def test_메타데이터_주소는_MCP_aud의_호스트와_경로_사이에_well_known_경로를_넣은_것이다(mcp_on, audience, url):
    mcp_on("MCP_AUDIENCE", audience)
    assert resource_metadata_url() == url


def test_401과_403의_메타데이터_주소는_요청의_Host를_따르지_않는다(probe, tokens):
    headers = {"Host": "other.example.net"}
    assert METADATA in probe.get("/mcp/whoami", headers=headers).headers["WWW-Authenticate"]
    headers |= mcp_token(tokens)
    assert METADATA in probe.get("/mcp/whoami", headers=headers).headers["WWW-Authenticate"]


# ============ 쓰기 scope (쓰기 세션을 받을 때) ============

@pytest.mark.parametrize("path", ["/mcp/write", "/mcp/commit", "/mcp/session-first"])
def test_쓰기_scope_없는_MCP_토큰이_쓰기_세션을_받으면_세션을_열기_전에_403이다(probe, tokens, ran, db_sessions, path):
    r = probe.post(path, headers=mcp_token(tokens, READ))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == WRITE_CHALLENGE
    assert ran == []
    assert db_sessions.opened == []


@pytest.mark.parametrize("path", ["/mcp/write", "/mcp/commit", "/mcp/session-first"])
def test_읽기와_쓰기_scope가_있으면_쓰기_세션을_받는다(probe, tokens, ran, path):
    r = probe.post(path, headers=mcp_token(tokens, READ, WRITE, sub="member-7"))
    assert r.status_code == 200
    assert r.json() == {"sub": "member-7"}
    assert len(ran) == 1


def test_읽기_scope_없이_쓰기_scope만_있으면_쓰기_경로도_403이다(probe, tokens, ran):
    r = probe.post("/mcp/write", headers=mcp_token(tokens, WRITE))
    assert r.status_code == 403
    assert ran == []


def test_scope가_하나도_없는_토큰은_쓰기_경로에서도_읽기_scope를_먼저_요구한다(probe, tokens, ran):
    r = probe.post("/mcp/session-first", headers=mcp_token(tokens))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == READ_CHALLENGE
    assert ran == []


def test_읽기_scope만_있어도_읽기_세션은_받는다(probe, tokens, ran):
    assert probe.get("/mcp/whoami", headers=mcp_token(tokens, READ)).status_code == 200
    assert ran == ["whoami"]


def test_세션을_먼저_받는_MCP_경로도_토큰이_없으면_세션을_열기_전에_401이다(probe, ran, db_sessions):
    r = probe.post("/mcp/session-first")
    assert r.status_code == 401
    assert ran == []
    assert db_sessions.opened == []


def test_세션을_먼저_받는_MCP_경로에_기존_API_토큰이_오면_401이다(probe, tokens, ran):
    assert probe.post("/mcp/session-first", headers=tokens.member()).status_code == 401
    assert ran == []


def test_쓰기_scope_이름은_설정을_따른다(probe, tokens, mcp_on):
    mcp_on("MCP_READ_SCOPE", "calendar.read")
    mcp_on("MCP_WRITE_SCOPE", "calendar.write")
    r = probe.post("/mcp/write", headers=mcp_token(tokens, "calendar.read", WRITE))
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == (
        f'Bearer error="insufficient_scope", scope="calendar.read calendar.write", resource_metadata="{METADATA}"'
    )
    assert probe.post("/mcp/write", headers=mcp_token(tokens, "calendar.read", "calendar.write")).status_code == 200


@pytest.mark.parametrize("path", ["/other/write", "/mcp/plain-write"])
def test_MCP가_아닌_경로의_쓰기_세션은_토큰의_scope를_보지_않는다(probe, tokens, ran, path):
    assert probe.post(path).status_code == 200
    assert probe.post(path, headers=tokens.member()).status_code == 200
    assert probe.post(path, headers=mcp_token(tokens, READ)).status_code == 200
    assert len(ran) == 3


def test_기존_API의_쓰기는_앱_토큰으로_그대로_된다(mcp_on, tokens):
    from app.main import app

    client = TestClient(app)
    r = client.post("/v1/tags/groups", json={"name": "그룹", "color": "#FF5733"}, headers=tokens.member())
    assert r.status_code == 201


def test_OIDC를_끄면_MCP_경로는_mock_사용자로_쓰기_세션까지_받는다(probe, mcp_on, ran):
    mcp_on("OIDC_ENABLED", False)
    r = probe.post("/mcp/write")
    assert r.status_code == 200
    assert r.json() == {"sub": "test-user-id"}


def test_한_요청에서_MCP_토큰은_한_번만_검증한다(probe, tokens, monkeypatch):
    calls = []
    original = oidc_client.verify_token

    async def counting(token, audience=None):
        calls.append(audience)
        return await original(token, audience)

    monkeypatch.setattr(oidc_client, "verify_token", counting)
    assert probe.post("/mcp/session-first", headers=mcp_token(tokens, READ, WRITE)).status_code == 200
    # AuthMiddleware의 기본 audience 검증 한 번, MCP audience 검증 한 번
    assert calls == [None, MCP_AUDIENCE]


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


@pytest.mark.parametrize("application", ["main", "probe"])
def test_쓰기_세션을_받는_모든_경로는_쓰기_권한_확인을_거친다(application):
    """get_db_transactional은 require_write_permission에 의존하므로 쓰기 세션을 받는 경로는 모두 그 확인을 거친다"""
    from app.db.session import get_db_committing, require_write_permission
    from app.main import app

    target = app if application == "main" else _probe_app([])
    writers = 0
    for route in _routes(target):
        calls = _dependency_calls(route.dependant)
        if calls & {get_db_transactional, get_db_committing}:
            writers += 1
            assert require_write_permission in calls, route.path
    assert writers > 0


@pytest.mark.parametrize("application", ["main", "probe"])
def test_get_mcp_user를_거치는_경로는_모두_McpRoute다(application):
    """시험용 앱의 /other/mcp-user만 예외다 (MCP가 아닌 경로에서 쓰면 오류인지 보는 경로)"""
    from app.main import app

    target = app if application == "main" else _probe_app([])
    mcp_routes = 0
    for route in _routes(target):
        if route.path == "/other/mcp-user":
            continue
        uses_mcp_user = get_mcp_user in _dependency_calls(route.dependant)
        is_mcp = isinstance(route.original_route, McpRoute)
        assert uses_mcp_user == is_mcp, route.path
        mcp_routes += is_mcp
    if application == "probe":
        assert mcp_routes == 6
