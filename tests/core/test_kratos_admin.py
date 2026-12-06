"""Kratos admin API 클라이언트의 호출 확인 토큰 (app/core/kratos_admin.py)

HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID를 설정하면 admin 요청마다 발급자 discovery의 token_endpoint에서 client_credentials로 받은
토큰을 Authorization: Bearer로 싣는다. 비어 있으면 헤더 없이 부른다.
"""
import logging
from urllib.parse import parse_qs

import httpx
import pytest

import app.core.config as app_config
from app.core import kratos_admin
from app.core.auth import oidc_client

ISSUER = "https://auth.example.com/"
DISCOVERY = "https://auth.example.com/.well-known/openid-configuration"
TOKEN_URL = "https://auth.example.com/oauth2/token"
ADMIN_URL = "https://auth.example.com/identity/"
CLIENT_ID = "backend-admin"
CLIENT_SECRET = "s3cr3t-client-value"
AUDIENCE = "kratos-admin"


class FakeAuthServer:
    """discovery, 토큰 발급, admin API(/identity/admin/...)에 답한다"""

    def __init__(self):
        self.metadata = {"issuer": ISSUER, "token_endpoint": TOKEN_URL}
        self.discovery_down = False
        self.token_requests: list[httpx.Request] = []
        self.admin_requests: list[httpx.Request] = []
        self.token_down = False
        self.token_status = 200
        self.token_body: dict | bytes | None = None
        self.expires_in: object = 3600
        self.admin_status: int | None = None
        self.path_answers: dict[str, int | str] = {}  # 경로별 응답 코드, "down"이면 연결 오류
        self.pages = [[{"id": "a"}], [{"id": "b"}]]
        self.issued = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == DISCOVERY:
            if self.discovery_down:
                raise httpx.ConnectError("discovery down", request=request)
            return httpx.Response(200, json=self.metadata)
        if url == TOKEN_URL:
            if self.token_down:
                raise httpx.ConnectError("token down", request=request)
            self.token_requests.append(request)
            if self.token_status != 200:
                return httpx.Response(self.token_status, json={"error": "invalid_client"})
            if isinstance(self.token_body, bytes):
                return httpx.Response(200, content=self.token_body)
            if self.token_body is not None:
                return httpx.Response(200, json=self.token_body)
            self.issued += 1
            body = {"access_token": f"access-token-{self.issued}", "token_type": "bearer"}
            if self.expires_in is not None:
                body["expires_in"] = self.expires_in
            return httpx.Response(200, json=body)
        self.admin_requests.append(request)
        answer = self.path_answers.get(request.url.path)
        if answer == "down":
            raise httpx.ConnectError("admin down", request=request)
        if answer is not None:
            return httpx.Response(answer)
        if self.admin_status is not None:
            return httpx.Response(self.admin_status)
        path = request.url.path
        if request.method == "GET" and path == "/identity/admin/identities":
            index = int(request.url.params.get("page_token") or 0)
            headers = {}
            if index + 1 < len(self.pages):
                headers["Link"] = f'</admin/identities?page_token={index + 1}>; rel="next"'
            return httpx.Response(200, json=self.pages[index], headers=headers)
        if request.method == "POST" and path == "/identity/admin/identities":
            return httpx.Response(201, json={"id": "created"})
        if request.method == "DELETE":
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def server(monkeypatch):
    fake = FakeAuthServer()
    real_client = httpx.AsyncClient

    class RoutedClient(real_client):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(fake)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", RoutedClient)
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_URL", ADMIN_URL)
    monkeypatch.setattr(app_config.settings, "OIDC_ISSUER_URL", ISSUER)
    monkeypatch.setattr(app_config.settings, "OIDC_DISCOVERY_URL", None)
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID", "")
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET", "")
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE", "")
    monkeypatch.setattr(kratos_admin, "_token", None)
    oidc_client._metadata_cache.clear()
    yield fake
    oidc_client._metadata_cache.clear()


@pytest.fixture
def configured(server, monkeypatch):
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID", CLIENT_ID)
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET", CLIENT_SECRET)
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE", AUDIENCE)
    return server


# (이름, 부르는 함수, 실패했을 때 돌려주는 값)
CALLS = [
    ("revoke_sessions", lambda: kratos_admin.revoke_sessions("id-1"), False),
    ("delete_identity", lambda: kratos_admin.delete_identity("id-1"), False),
    ("list_identities", lambda: kratos_admin.list_identities(), None),
    ("create_identity", lambda: kratos_admin.create_identity("guest", {"handle": "h"}, "pw"), None),
]
CALL_IDS = [name for name, _, _ in CALLS]


def _authorizations(server) -> list[str | None]:
    return [r.headers.get("authorization") for r in server.admin_requests]


# ============ 헤더 ============

@pytest.mark.parametrize("name,call,failure", CALLS, ids=CALL_IDS)
@pytest.mark.asyncio
async def test_설정하지_않으면_admin_요청에_Authorization이_없다(server, name, call, failure):
    result = await call()

    assert result != failure
    assert server.admin_requests
    assert _authorizations(server) == [None] * len(server.admin_requests)
    assert server.token_requests == []


@pytest.mark.parametrize("name,call,failure", CALLS, ids=CALL_IDS)
@pytest.mark.asyncio
async def test_설정하면_admin_요청마다_Bearer_토큰을_싣는다(configured, name, call, failure):
    result = await call()

    assert result != failure
    assert server_requests_all_have(configured, "Bearer access-token-1")


def server_requests_all_have(server, authorization: str) -> bool:
    return bool(server.admin_requests) and _authorizations(server) == [authorization] * len(server.admin_requests)


@pytest.mark.asyncio
async def test_목록의_다음_페이지에도_토큰을_싣는다(configured):
    identities = await kratos_admin.list_identities()

    assert identities == [{"id": "a"}, {"id": "b"}]
    assert len(configured.admin_requests) == 2
    assert server_requests_all_have(configured, "Bearer access-token-1")
    assert len(configured.token_requests) == 1


# ============ 토큰 요청 ============

@pytest.mark.asyncio
async def test_토큰은_token_endpoint에_client_secret_post_폼으로_요청한다(configured):
    await kratos_admin.delete_identity("id-1")

    [request] = configured.token_requests
    assert request.method == "POST"
    assert str(request.url) == TOKEN_URL
    assert request.headers["content-type"] == "application/x-www-form-urlencoded"
    assert "authorization" not in request.headers
    assert parse_qs(request.content.decode(), keep_blank_values=True) == {
        "grant_type": ["client_credentials"],
        "client_id": [CLIENT_ID],
        "client_secret": [CLIENT_SECRET],
        "audience": [AUDIENCE],
    }


@pytest.mark.asyncio
async def test_토큰은_만료_전까지_여러_호출에서_다시_쓴다(configured):
    for name, call, failure in CALLS:
        assert await call() != failure, name

    assert len(configured.token_requests) == 1
    assert server_requests_all_have(configured, "Bearer access-token-1")


@pytest.mark.asyncio
async def test_만료가_가까운_토큰은_새로_받는다(configured, monkeypatch):
    configured.expires_in = 60
    monkeypatch.setattr(kratos_admin, "TOKEN_EXPIRY_MARGIN_SECONDS", 60)

    await kratos_admin.delete_identity("id-1")
    await kratos_admin.delete_identity("id-2")

    assert len(configured.token_requests) == 2
    assert _authorizations(configured) == ["Bearer access-token-1"] * 3 + ["Bearer access-token-2"] * 3


@pytest.mark.asyncio
async def test_만료_여유보다_오래_남은_토큰은_다시_쓴다(configured, monkeypatch):
    configured.expires_in = 61
    monkeypatch.setattr(kratos_admin, "TOKEN_EXPIRY_MARGIN_SECONDS", 60)

    await kratos_admin.delete_identity("id-1")
    await kratos_admin.delete_identity("id-2")

    assert len(configured.token_requests) == 1


@pytest.mark.asyncio
async def test_expires_in이_없는_토큰은_다시_쓰지_않는다(configured):
    configured.expires_in = None

    await kratos_admin.delete_identity("id-1")
    await kratos_admin.delete_identity("id-2")

    assert len(configured.token_requests) == 2


@pytest.mark.parametrize("name,call,failure", CALLS, ids=CALL_IDS)
@pytest.mark.asyncio
async def test_admin_API가_401이면_실패하고_다음_호출에서_토큰을_새로_받는다(configured, name, call, failure):
    configured.admin_status = 401
    assert await call() == failure
    assert len(configured.admin_requests) == 1  # 실패한 요청을 다시 보내지 않는다

    configured.admin_status = None
    assert await call() != failure

    assert len(configured.token_requests) == 2
    assert _authorizations(configured)[0] == "Bearer access-token-1"
    assert set(_authorizations(configured)[1:]) == {"Bearer access-token-2"}


@pytest.mark.asyncio
async def test_401이_아닌_실패는_토큰을_버리지_않는다(configured):
    configured.admin_status = 500
    assert await kratos_admin.delete_identity("id-1") is False
    configured.admin_status = None
    assert await kratos_admin.delete_identity("id-1") is True

    assert len(configured.token_requests) == 1


def _break(server, how):
    if how == "discovery_down":
        server.discovery_down = True
    elif how == "no_token_endpoint":
        server.metadata = {"issuer": ISSUER}
    elif how == "token_down":
        server.token_down = True
    elif how == "status_400":
        server.token_status = 400
    elif how == "status_500":
        server.token_status = 500
    elif how == "no_access_token":
        server.token_body = {"token_type": "bearer", "expires_in": 3600}
    elif how == "empty_access_token":
        server.token_body = {"access_token": "", "expires_in": 3600}
    elif how == "access_token_not_string":
        server.token_body = {"access_token": 123, "expires_in": 3600}
    elif how == "not_json":
        server.token_body = b"<html>"
    else:
        server.token_body = ["access_token"]


TOKEN_FAILURES = [
    "discovery_down", "no_token_endpoint", "token_down", "status_400", "status_500", "no_access_token",
    "empty_access_token", "access_token_not_string", "not_json", "not_object",
]


@pytest.mark.parametrize("how", TOKEN_FAILURES)
@pytest.mark.parametrize("name,call,failure", CALLS, ids=CALL_IDS)
@pytest.mark.asyncio
async def test_토큰을_받지_못하면_admin_요청_없이_실패_값을_돌려준다(configured, name, call, failure, how, caplog):
    _break(configured, how)

    with caplog.at_level(logging.WARNING, logger="app.core.kratos_admin"):
        assert await call() == failure

    assert configured.admin_requests == []
    assert any(r.levelno == logging.WARNING for r in caplog.records)


@pytest.mark.asyncio
async def test_토큰을_받지_못한_뒤에는_다음_호출에서_다시_요청한다(configured):
    configured.token_status = 500
    assert await kratos_admin.delete_identity("id-1") is False
    configured.token_status = 200

    assert await kratos_admin.delete_identity("id-1") is True
    assert _authorizations(configured) == ["Bearer access-token-1"] * 3


# ============ 주소 ============

@pytest.mark.asyncio
async def test_admin_경로는_HIPSTER_TIMER_AUTH_ADMIN_URL의_경로_아래로_보낸다(server):
    await kratos_admin.list_identities()
    await kratos_admin.delete_identity("id-1")
    await kratos_admin.revoke_sessions("id-1")
    await kratos_admin.create_identity("guest", {"handle": "h"}, "pw")

    assert [str(r.url) for r in server.admin_requests] == [
        "https://auth.example.com/identity/admin/identities?page_size=250",
        "https://auth.example.com/identity/admin/identities?page_token=1",
        "https://auth.example.com/identity/admin/oauth2/auth/sessions/consent?subject=id-1&all=true",
        "https://auth.example.com/identity/admin/oauth2/auth/sessions/login?subject=id-1",
        "https://auth.example.com/identity/admin/identities/id-1",
        "https://auth.example.com/identity/admin/identities/id-1/sessions",
        "https://auth.example.com/identity/admin/identities",
    ]


# ============ identity 삭제 전 OAuth2 세션 폐기 ============

CONSENT_SESSIONS = "/identity/admin/oauth2/auth/sessions/consent"
LOGIN_SESSIONS = "/identity/admin/oauth2/auth/sessions/login"
IDENTITY = "/identity/admin/identities/id-1"
DELETE_SEQUENCE = [("DELETE", CONSENT_SESSIONS), ("DELETE", LOGIN_SESSIONS), ("DELETE", IDENTITY)]


def _calls(server) -> list[tuple[str, str]]:
    return [(r.method, r.url.path) for r in server.admin_requests]


@pytest.mark.asyncio
async def test_identity를_지우면_승인_세션_로그인_세션_identity_순서로_요청한다(server):
    assert await kratos_admin.delete_identity("id-1") is True

    assert [(r.method, str(r.url)) for r in server.admin_requests] == [
        ("DELETE", "https://auth.example.com/identity/admin/oauth2/auth/sessions/consent?subject=id-1&all=true"),
        ("DELETE", "https://auth.example.com/identity/admin/oauth2/auth/sessions/login?subject=id-1"),
        ("DELETE", "https://auth.example.com/identity/admin/identities/id-1"),
    ]


@pytest.mark.asyncio
async def test_폐기할_세션이_없어_204로_답하면_identity를_지운다(server):
    server.path_answers = {CONSENT_SESSIONS: 204, LOGIN_SESSIONS: 204}

    assert await kratos_admin.delete_identity("id-1") is True
    assert _calls(server) == DELETE_SEQUENCE


ANSWER_FAILURES = [400, 401, 403, 404, 500, 503, 200, 301, 307, "down"]


@pytest.mark.parametrize("answer", ANSWER_FAILURES)
@pytest.mark.asyncio
async def test_승인_세션_폐기가_실패하면_로그인_세션과_identity를_건드리지_않는다(server, answer):
    server.path_answers = {CONSENT_SESSIONS: answer}

    assert await kratos_admin.delete_identity("id-1") is False
    assert _calls(server) == DELETE_SEQUENCE[:1]


@pytest.mark.parametrize("answer", ANSWER_FAILURES)
@pytest.mark.asyncio
async def test_로그인_세션_폐기가_실패하면_identity를_지우지_않는다(server, answer):
    server.path_answers = {LOGIN_SESSIONS: answer}

    assert await kratos_admin.delete_identity("id-1") is False
    assert _calls(server) == DELETE_SEQUENCE[:2]


@pytest.mark.parametrize("failing", [CONSENT_SESSIONS, LOGIN_SESSIONS])
@pytest.mark.asyncio
async def test_일부만_폐기한_뒤_다시_부르면_승인_세션부터_모두_다시_요청한다(server, failing):
    server.path_answers = {failing: 500}
    assert await kratos_admin.delete_identity("id-1") is False
    server.path_answers = {}
    server.admin_requests.clear()

    assert await kratos_admin.delete_identity("id-1") is True
    assert _calls(server) == DELETE_SEQUENCE


@pytest.mark.asyncio
async def test_세션을_폐기한_뒤_identity가_이미_없으면_성공으로_본다(server):
    server.path_answers = {IDENTITY: 404}

    assert await kratos_admin.delete_identity("id-1") is True
    assert _calls(server) == DELETE_SEQUENCE


@pytest.mark.asyncio
async def test_세_요청_모두에_같은_Bearer_토큰을_싣는다(configured):
    assert await kratos_admin.delete_identity("id-1") is True

    assert _calls(configured) == DELETE_SEQUENCE
    assert server_requests_all_have(configured, "Bearer access-token-1")
    assert len(configured.token_requests) == 1


@pytest.mark.parametrize("failing", [CONSENT_SESSIONS, LOGIN_SESSIONS])
@pytest.mark.asyncio
async def test_세션_폐기가_401이면_토큰을_버리고_다음_호출에서_새로_받는다(configured, failing):
    configured.path_answers = {failing: 401}
    assert await kratos_admin.delete_identity("id-1") is False
    configured.path_answers = {}

    assert await kratos_admin.delete_identity("id-1") is True
    assert len(configured.token_requests) == 2
    assert _authorizations(configured)[-3:] == ["Bearer access-token-2"] * 3


@pytest.mark.asyncio
async def test_subject는_쿼리_값으로_인코딩해_보낸다(server):
    await kratos_admin.delete_identity("a b&c=d/e")

    consent, login, _ = server.admin_requests
    assert consent.url.params["subject"] == "a b&c=d/e"
    assert consent.url.params["all"] == "true"
    assert login.url.params["subject"] == "a b&c=d/e"
    assert set(login.url.params) == {"subject"}


@pytest.mark.asyncio
async def test_HIPSTER_TIMER_AUTH_ADMIN_URL이_비어_있으면_세션_폐기도_요청하지_않는다(server, monkeypatch):
    monkeypatch.setattr(app_config.settings, "HIPSTER_TIMER_AUTH_ADMIN_URL", "")

    assert await kratos_admin.delete_identity("id-1") is False
    assert server.admin_requests == []


# ============ 로그 ============

@pytest.mark.asyncio
async def test_비밀과_토큰은_로그에_남지_않는다(configured, caplog):
    with caplog.at_level(logging.DEBUG):
        await kratos_admin.list_identities()
        configured.admin_status = 401
        await kratos_admin.delete_identity("id-1")
        configured.admin_status = None
        for how in TOKEN_FAILURES:
            fresh = FakeAuthServer()
            configured.__dict__.update(fresh.__dict__)
            _break(configured, how)
            await kratos_admin.revoke_sessions("id-1")

    logged = "\n".join(
        [caplog.text]
        + [str(r.args) for r in caplog.records]
        + [str(r.exc_info) for r in caplog.records if r.exc_info]
    )
    assert configured.issued == 0  # 마지막 상태는 토큰 발급 실패
    assert CLIENT_SECRET not in logged
    assert "access-token-" not in logged
