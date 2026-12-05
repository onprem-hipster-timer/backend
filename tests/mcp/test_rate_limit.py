"""MCP 서버 경로의 요청 한도 (app/ratelimit/config.py의 /mcp 규칙)

/mcp는 MCP 토큰의 사용자(sub)로 센다. 같은 IP의 다른 사용자는 따로, 토큰이 없으면 IP로 센다.
"""
import pytest

from app.ratelimit.config import get_rule_for_request
from app.ratelimit.limiter import reset_limiter
from app.ratelimit.storage.memory import reset_storage
from tests.mcp.conftest import READ, WRITE, Mcp, mcp_token

pytestmark = pytest.mark.ratelimit

LIMIT = get_rule_for_request("POST", "/mcp").max_requests


@pytest.fixture(autouse=True)
def limited(mcp_on):
    mcp_on("RATE_LIMIT_ENABLED", True)
    # 직접 연결한 시험 클라이언트의 IP로 센다
    mcp_on("PROXY_FORCE", False)
    mcp_on("CF_ENABLED", False)
    reset_storage()
    reset_limiter()
    yield
    reset_storage()
    reset_limiter()


def test_mcp는_한_규칙으로_센다():
    rule = get_rule_for_request("POST", "/mcp")
    assert rule.path_pattern == "/mcp"
    assert not rule.per_ip


def test_한도를_넘으면_429다(mcp):
    for _ in range(LIMIT):
        assert mcp.post("tools/list").status_code == 200
    r = mcp.post("tools/list")
    assert r.status_code == 429
    assert "Retry-After" in r.headers


def test_같은_IP라도_MCP_토큰의_사용자마다_따로_센다(mcp, other):
    for _ in range(LIMIT):
        mcp.post("tools/list")
    assert mcp.post("tools/list").status_code == 429
    r = other.post("tools/list")
    assert r.status_code == 200
    assert r.headers["X-RateLimit-Remaining"] == str(LIMIT - 1)


def test_같은_사용자의_다른_토큰도_함께_센다(client, tokens):
    first = Mcp(client, mcp_token(tokens, READ))
    second = Mcp(client, mcp_token(tokens, READ, WRITE))
    for _ in range(LIMIT):
        first.post("tools/list")
    assert second.post("tools/list").status_code == 429


def test_앱_토큰은_mcp에서_사용자로_세지_않는다(client, tokens, mcp):
    """앱 토큰은 MCP 경로의 토큰이 아니므로 IP로 센다 (MCP 토큰의 사용자 한도와 섞이지 않는다)"""
    app_user = Mcp(client, tokens.member("member-1"))
    for _ in range(LIMIT):
        assert app_user.post("tools/list").status_code == 401
    assert app_user.post("tools/list").status_code == 429
    assert mcp.post("tools/list").status_code == 200
