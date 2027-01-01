"""
OIDC 인증 패키지

joserfc 기반 OIDC discovery 및 JWT Access Token 검증. 모든 API 엔드포인트를 보호하고
CurrentUser 컨텍스트를 제공한다. 책임별로 분리:

- model:        CurrentUser (인증 주체 모델)
- audience:     AudiencePolicy (토큰 aud 규칙) / app_audience_policy (앱 토큰의 규칙)
- client:       OIDCClient / oidc_client (discovery·JWKS·토큰 검증)
- client_credentials: ClientCredentials (이 서버가 다른 서버를 부를 때 싣는 토큰)
- service_token: verify_service_token (다른 서버가 내부 엔드포인트를 부를 때 싣는 토큰의 확인)
- dependencies: get_current_user / get_optional_current_user / get_current_user_synced,
                ensure_member (게스트 토큰 거부) / require_schema_id (schema_id 클레임 필수) /
                authenticate_request (토큰 검증만) / verify_access_token (토큰 문자열 검증)
- middleware:   AuthMiddleware (request.state 사전 설정)

하위호환: 기존 `from app.core.auth import X`가 그대로 동작하도록 공개 심볼을 재export한다.
"""
from app.core.auth.client import OIDCClient, oidc_client
from app.core.auth.dependencies import (
    authenticate_request,
    ensure_member,
    get_current_user,
    get_current_user_synced,
    get_optional_current_user,
    require_schema_id,
    security,
    verify_access_token,
)
from app.core.auth.middleware import AuthMiddleware
from app.core.auth.model import CurrentUser

__all__ = [
    "CurrentUser",
    "OIDCClient",
    "oidc_client",
    "security",
    "authenticate_request",
    "verify_access_token",
    "ensure_member",
    "require_schema_id",
    "get_current_user",
    "get_optional_current_user",
    "get_current_user_synced",
    "AuthMiddleware",
]
