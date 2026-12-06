"""토큰 aud 규칙(AudiencePolicy)과 앱·MCP 토큰의 규칙"""
from types import SimpleNamespace

import pytest

from app.core.auth.audience import ANY_AUDIENCE, AudiencePolicy, app_audience_policy
from app.core.auth.mcp import mcp_audience_policy


@pytest.mark.parametrize(
    "policy, audiences, accepted",
    [
        (AudiencePolicy(required="a"), ["a"], True),
        (AudiencePolicy(required="a"), ["b", "a"], True),
        (AudiencePolicy(required="a"), ["b"], False),
        (AudiencePolicy(required="a"), [], False),
        (AudiencePolicy(rejected=frozenset({"x"})), ["a", "x"], False),
        (AudiencePolicy(rejected=frozenset({"x"})), ["a"], True),
        (AudiencePolicy(required="a", rejected=frozenset({"x"})), ["a", "x"], False),
        (ANY_AUDIENCE, [], True),
        (ANY_AUDIENCE, ["anything"], True),
    ],
    ids=[
        "요구한_값만", "요구한_값과_다른_값", "요구한_값이_없음", "aud가_비었음",
        "거절한_값이_있음", "거절한_값이_없음", "요구한_값이_있어도_거절한_값이_있으면_거절",
        "규칙이_비면_빈_aud도_받음", "규칙이_비면_어떤_aud도_받음",
    ],
)
def test_규칙은_요구한_값이_있고_거절한_값이_없는_aud만_받는다(policy, audiences, accepted):
    assert policy.accepts(audiences) is accepted


def test_앱_토큰은_OIDC_AUDIENCE를_요구하고_MCP_토큰을_거절한다():
    policy = app_audience_policy(SimpleNamespace(OIDC_AUDIENCE="app", MCP_AUDIENCE="https://mcp.example.com"))
    assert policy.accepts(["app"])
    assert not policy.accepts(["other"])
    assert not policy.accepts(["app", "https://mcp.example.com"])


def test_OIDC_AUDIENCE가_비면_앱_토큰의_aud는_요구하지_않고_MCP_토큰만_거절한다():
    policy = app_audience_policy(SimpleNamespace(OIDC_AUDIENCE="", MCP_AUDIENCE="https://mcp.example.com"))
    assert policy.accepts(["anything"])
    assert not policy.accepts(["https://mcp.example.com"])


def test_MCP_AUDIENCE가_비면_앱_토큰은_거절하는_aud가_없다():
    policy = app_audience_policy(SimpleNamespace(OIDC_AUDIENCE="app", MCP_AUDIENCE=""))
    assert policy.accepts(["app", ""])
    assert policy == AudiencePolicy(required="app")


def test_MCP_토큰은_MCP_AUDIENCE를_요구하고_앱_audience가_함께_있어도_받는다():
    policy = mcp_audience_policy(SimpleNamespace(OIDC_AUDIENCE="app", MCP_AUDIENCE="https://mcp.example.com"))
    assert policy.accepts(["https://mcp.example.com"])
    assert policy.accepts(["app", "https://mcp.example.com"])
    assert not policy.accepts(["app"])
