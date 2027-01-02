"""
토큰 aud 규칙

OIDCClient.verify_token은 aud를 AudiencePolicy로만 확인하고, 어떤 값을 요구하거나 거절할지는 규칙을 만드는 쪽이 정한다.
앱 토큰의 규칙은 app_audience_policy, MCP 토큰의 규칙은 app.core.auth.mcp.mcp_audience_policy다.
"""
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class AudiencePolicy:
    """aud가 required를 담고 rejected 중 어느 것도 담지 않으면 받는다. required가 None이면 요구하는 값이 없다"""

    required: str | None = None
    rejected: frozenset[str] = frozenset()

    def accepts(self, audiences: Iterable[str]) -> bool:
        values = set(audiences)
        if self.required is not None and self.required not in values:
            return False
        return values.isdisjoint(self.rejected)


# aud를 보지 않는 규칙. aud를 따로 확인하는 호출부(app/core/auth/service_token.py)가 쓴다
ANY_AUDIENCE = AudiencePolicy()


def app_audience_policy(settings: Any) -> AudiencePolicy:
    """앱 토큰의 규칙. OIDC_AUDIENCE가 있으면 요구하고, MCP 토큰(aud에 MCP_RESOURCE)은 OIDC_AUDIENCE를 함께 담아도 거절한다"""
    return AudiencePolicy(
        required=settings.OIDC_AUDIENCE or None,
        rejected=frozenset({settings.MCP_RESOURCE}) if settings.MCP_RESOURCE else frozenset(),
    )
