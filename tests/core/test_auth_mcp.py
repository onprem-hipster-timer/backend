"""MCP 토큰 인증 (app/core/auth/mcp.py)

- aud에 MCP_AUDIENCE가 있는 토큰은 MCP 경로에서만 받고, 그 밖의 경로의 토큰(aud에 OIDC_AUDIENCE)은 MCP 경로에서 받지 않는다
- MCP 경로는 읽기 scope가 있어야 하고, 쓰기 세션(get_db_transactional, CommittingSession)은 쓰기 scope까지 있어야 한다
- scope는 토큰의 scp(문자열 목록)나 scope(공백으로 나눈 문자열)에서만 읽는다

MCP 경로는 이 파일의 시험용 라우터(/mcp/...)로 확인한다.
"""
import time

import pytest
from fastapi import APIRouter, Depends, FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel

import app.core.config as app_config
from app.core.auth import AuthMiddleware, oidc_client
from app.core.auth.mcp import get_mcp_user, is_mcp_route, token_scopes
from app.db.session import CommittingSession, get_db, get_db_transactional
from tests.domain.guest.conftest import AUDIENCE, HOOK_AUDIENCE, ISSUER, Tokens, _settings_objects

MCP_AUDIENCE = "https://mcp.example.com"
READ = "mcp:read"
WRITE = "mcp:write"
WRITE_CHALLENGE = 'Bearer error="insufficient_scope", scope="mcp:read mcp:write"'
READ_CHALLENGE = 'Bearer error="insufficient_scope", scope="mcp:read"'


# ============ 시험용 MCP 라우터 ============

def _probe_app(ran: list[str]) -> FastAPI:
    """MCP 경로 몇 개와 MCP가 아닌 경로를 단 앱. 본문이 실행된 경로 이름을 ran에 남긴다"""
    mcp = APIRouter(prefix="/mcp")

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

    other = APIRouter()

    @other.post("/other/write")
    def other_write(session: Session = Depends(get_db_transactional)):
        ran.append("other-write")
        return {}

    @other.get("/other/mcp-user")
    def other_mcp_user(user=Depends(get_mcp_user)):
        return {"sub": user.sub}

    @other.post("/mcpx/write")
    def mcpx_write(session: Session = Depends(get_db_transactional)):
        ran.append("mcpx-write")
        return {}

    probe = FastAPI()
    probe.add_middleware(AuthMiddleware)
    probe.include_router(mcp)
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
    assert r.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'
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
    assert r.headers["WWW-Authenticate"] == "Bearer"
    assert ran == []


@pytest.mark.parametrize("authorization", ["Bearer not-a-jwt", "Basic dXNlcjpwYXNz", "Bearer"])
def test_MCP_경로에_토큰_모양이_아닌_값이_오면_401이다(probe, authorization):
    assert probe.get("/mcp/whoami", headers={"Authorization": authorization}).status_code == 401


def test_만료된_MCP_토큰은_401이다(probe, tokens):
    now = int(time.time())
    headers = mcp_token(tokens, READ, WRITE, iat=now - 600, nbf=now - 600, exp=now - 60)
    r = probe.get("/mcp/whoami", headers=headers)
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == 'Bearer error="invalid_token"'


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


def test_MCP_경로는_접두사_아래에_선언한_경로다():
    from types import SimpleNamespace

    def connection(path):
        return SimpleNamespace(scope={"route": SimpleNamespace(path=path)})

    assert is_mcp_route(connection("/mcp"))
    assert is_mcp_route(connection("/mcp/tools/{name}"))
    assert not is_mcp_route(connection("/mcpx/write"))
    assert not is_mcp_route(connection("/v1/mcp"))
    assert not is_mcp_route(SimpleNamespace(scope={}))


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
    assert r.headers["WWW-Authenticate"] == 'Bearer error="insufficient_scope", scope="calendar.read"'
    assert probe.get("/mcp/whoami", headers=mcp_token(tokens, "calendar.read")).status_code == 200
