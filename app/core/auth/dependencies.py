"""
인증 의존성 (FastAPI Dependency)

- get_current_user: 인증 게이트(실패 시 401). AuthMiddleware가 채운 request.state를 재사용.
  게스트 토큰은 403 (ensure_member). 게스트를 받는 경로는 app/domain/guest/dependencies.py를 쓴다.
- get_optional_current_user: 선택적 인증(미인증 허용 엔드포인트용).
- get_current_user_synced: 인증 + 최소 표시 프로필 JIT 동기화(인증 REST 라우터용).
"""
import logging

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.core.auth.audience import AudiencePolicy
from app.core.auth.client import oidc_client
from app.core.auth.model import CurrentUser
import app.core.config as app_config
from app.core.config import settings
from app.db.session import get_db_transactional

logger = logging.getLogger(__name__)

# HTTP Bearer 스키마
security = HTTPBearer(auto_error=False)


def require_schema_id(user: CurrentUser) -> CurrentUser:
    """토큰에 schema_id 클레임(비어 있지 않은 문자열)이 없으면 401 (회원과 게스트를 가릴 수 없다).

    검증한 토큰의 사용자에만 쓴다 (OIDC_ENABLED=false의 mock 사용자에는 쓰지 않는다).
    """
    if user.schema_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing 'schema_id' claim",
        )
    return user


def ensure_member(user: CurrentUser) -> CurrentUser:
    """회원 토큰만 통과시킨다. REST·GraphQL·WebSocket의 회원 인증이 모두 이 함수를 거친다.

    - 토큰에 schema_id 클레임이 없으면 401 (require_schema_id)
    - schema_id가 KRATOS_GUEST_SCHEMA_ID면 403. 그 밖의 값은 회원
    GUEST_ENABLED와 상관없이 같다.
    """
    require_schema_id(user)
    if user.is_guest:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Guest accounts cannot use this endpoint",
        )
    return user


async def authenticate_request(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None,
) -> CurrentUser:
    """토큰 검증만 한다 (회원·게스트 구분 없음). 라우트에는 get_current_user나 게스트 의존성을 쓴다.

    - AuthMiddleware에서 이미 검증된 경우 request.state에서 가져옴 (중복 검증 방지)
    - 그렇지 않으면 Authorization: Bearer <token> 헤더에서 토큰 추출 후 검증
    - OIDC_ENABLED=false인 경우 테스트용 mock 사용자 반환
    """
    # AuthMiddleware에서 이미 검증된 경우 재사용
    if hasattr(request.state, 'current_user') and request.state.current_user:
        return request.state.current_user

    # 인증 비활성화 시 테스트용 사용자 반환
    if not settings.OIDC_ENABLED:
        return CurrentUser.mock()

    # 토큰 없음
    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header missing",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return await verify_access_token(credentials.credentials)


async def verify_access_token(token: str, policy: AudiencePolicy | None = None) -> CurrentUser:
    """토큰 문자열을 검증해 사용자를 만든다 (서명·iss·aud·exp, sub 필수). 실패하면 401 (JWKS를 받지 못하면 503)

    policy는 OIDCClient.verify_token과 같다 (None이면 앱 토큰의 규칙)
    """
    claims = await oidc_client.verify_token(token, policy)

    # sub 클레임 필수
    sub = claims.get("sub")
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing 'sub' claim",
        )

    return CurrentUser.from_claims(claims)


async def get_current_user(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser:
    """
    FastAPI Dependency: 현재 인증된 회원 반환

    토큰 검증은 authenticate_request, 게스트 거부는 ensure_member가 한다.
    OIDC_ENABLED=false인 경우 테스트용 mock 사용자 반환
    """
    user = await authenticate_request(request, credentials)
    if settings.OIDC_ENABLED:
        ensure_member(user)
    return user


async def get_optional_current_user(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> CurrentUser | None:
    """
    FastAPI Dependency: 선택적 인증 (인증 없어도 접근 가능한 엔드포인트용)

    토큰이 없으면 None 반환, 토큰이 있으면 검증 후 CurrentUser 반환. 게스트 토큰은 403
    """
    # AuthMiddleware에서 이미 검증된 경우 재사용
    if hasattr(request.state, 'current_user') and request.state.current_user:
        user = request.state.current_user
        return ensure_member(user) if settings.OIDC_ENABLED else user

    if not settings.OIDC_ENABLED:
        return CurrentUser.mock()

    if not credentials:
        return None

    try:
        user = await authenticate_request(request, credentials)
    except HTTPException:
        return None
    # 게스트 토큰은 미인증으로 넘기지 않고 거부한다
    return ensure_member(user)


# 탈퇴를 신청한 휴면 계정이 쓸 수 있는 경로 (본인 프로필 조회, 탈퇴 신청·취소)
DORMANT_ALLOWED_ROUTES = frozenset({
    ("GET", "/v1/users/me"),
    ("POST", "/v1/users/me/deletion"),
    ("DELETE", "/v1/users/me/deletion"),
})


# 현재 약관 버전에 동의하지 않은 사용자도 부를 수 있는 경로 (동의하지 않으면 탈퇴할 수 있어야 한다)
CONSENT_ALLOWED_ROUTES = frozenset({
    ("GET", "/v1/users/me"),
    ("PUT", "/v1/users/me/consent"),
    ("PUT", "/v1/users/me/consent-notice"),
    ("POST", "/v1/users/me/deletion"),
    ("DELETE", "/v1/users/me/deletion"),
})


def get_current_user_synced(
        request: Request,
        current_user: CurrentUser = Depends(get_current_user),
        session: Session = Depends(get_db_transactional),
) -> CurrentUser:
    """
    FastAPI Dependency: 인증된 사용자 반환 + 표시 프로필 JIT 동기화

    모든 인증 REST 라우터에 적용한다. 인증된 사용자의 표준 OIDC 클레임으로
    UserProfile을 upsert하여, 프론트가 별도 프로필 조회를 호출하지 않아도 친구 목록/
    받은 요청 표시정보와 이메일 친추 인덱스를 준비한다.

    - `get_db_transactional`은 요청 내 1회만 평가(FastAPI 캐시)되므로 엔드포인트와
      **동일 세션**을 공유하고 요청 끝에 함께 commit된다.
    - 동기화는 SAVEPOINT(begin_nested) 안에서 수행한다. 동기화가 실패해도 엔드포인트
      트랜잭션을 오염시키지 않고 best-effort로 넘어간다(표시정보는 None으로 degrade).
    - MCP 도구 호출(app/core/auth/mcp.py mcp_tool_user)은 동기화하지 않는다. MCP 토큰은 표시 프로필의 출처가 아니다.
    - 파기한 계정은 프로필을 다시 만들지 않고 401, 휴면 계정은 DORMANT_ALLOWED_ROUTES 밖이면 423.
    - CONSENT_ENFORCED면 현재 약관 버전에 동의하지 않은 사용자는 CONSENT_ALLOWED_ROUTES 밖이면 428.
    """
    # 지연 import: domain.user.service가 app.core.auth.CurrentUser를 import하므로 순환 회피
    from app.domain.consent.exceptions import ConsentRequiredError
    from app.domain.consent.service import consent_pending
    from app.domain.user.exceptions import AccountDeletedError, AccountDeletionPendingError
    from app.core.auth.mcp import mcp_tool_user
    from app.domain.user.service import AccountState, UserProfileService, account_state

    if account_state(session, current_user.sub) == AccountState.DELETED:
        raise AccountDeletedError()

    if mcp_tool_user(request) is None:
        try:
            with session.begin_nested():
                UserProfileService(session, current_user).sync_from_current_user()
        except Exception as e:  # noqa: BLE001 - 동기화 실패는 요청을 막지 않는다
            logger.warning("User profile sync failed for sub=%s: %s", current_user.sub, e)

    if account_state(session, current_user.sub) == AccountState.DORMANT:
        if (request.method, request.url.path) not in DORMANT_ALLOWED_ROUTES:
            raise AccountDeletionPendingError()

    if (
        app_config.settings.CONSENT_ENFORCED
        and (request.method, request.url.path) not in CONSENT_ALLOWED_ROUTES
        and consent_pending(session, current_user.sub)
    ):
        raise ConsentRequiredError()

    return current_user
