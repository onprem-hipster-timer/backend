"""client credentials 토큰 (app/core/auth/client_credentials.py)

토큰 요청의 형식과 실패 응답마다의 처리는 tests/core/test_kratos_admin.py가 admin API 클라이언트를 거쳐 본다.
"""
from urllib.parse import parse_qs

import httpx
import pytest

import app.core.config as app_config
from app.core.auth import oidc_client
from app.core.auth.client_credentials import ClientCredentials
from tests.core.test_kratos_admin import ISSUER, FakeAuthServer


@pytest.fixture
def auth_server(monkeypatch):
    """httpx.AsyncClient의 요청에 답하는 발급자"""
    fake = FakeAuthServer()
    real_client = httpx.AsyncClient

    def routed(**kwargs):
        return real_client(**{**kwargs, "transport": httpx.MockTransport(fake)})

    monkeypatch.setattr(httpx, "AsyncClient", routed)
    monkeypatch.setattr(app_config.settings, "OIDC_ISSUER_URL", ISSUER)
    monkeypatch.setattr(app_config.settings, "OIDC_DISCOVERY_URL", None)
    oidc_client._metadata_cache.clear()
    yield fake
    oidc_client._metadata_cache.clear()


def _forms(server) -> list[tuple[str, str, str]]:
    forms = [parse_qs(request.content.decode()) for request in server.token_requests]
    return [(form["client_id"][0], form["client_secret"][0], form["audience"][0]) for form in forms]


@pytest.mark.asyncio
async def test_클라이언트마다_자기_audience의_토큰을_따로_받아_다시_쓴다(auth_server):
    first = ClientCredentials("client-a", "secret-a", "audience-a")
    second = ClientCredentials("client-b", "secret-b", "audience-b")

    tokens = [await c.token() for c in (first, second, first, second)]

    assert tokens == ["access-token-1", "access-token-2"] * 2
    assert _forms(auth_server) == [("client-a", "secret-a", "audience-a"), ("client-b", "secret-b", "audience-b")]


@pytest.mark.asyncio
async def test_가진_토큰은_받은_뒤부터_만료가_가까워지거나_버릴_때까지만_있다(auth_server):
    credentials = ClientCredentials("client", "secret", "audience")
    assert credentials.cached() is None

    await credentials.token()
    assert credentials.cached() == "access-token-1"

    credentials.discard()
    assert credentials.cached() is None

    auth_server.expires_in = 30  # 만료 여유와 같다
    assert await credentials.token() == "access-token-2"
    assert credentials.cached() is None


@pytest.mark.asyncio
async def test_받지_못하면_None이고_발급자가_다시_답하면_받는다(auth_server):
    credentials = ClientCredentials("client", "secret", "audience")
    auth_server.token_down = True
    assert await credentials.token() is None

    auth_server.token_down = False
    assert await credentials.token() == "access-token-1"
