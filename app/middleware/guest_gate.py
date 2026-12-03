"""
게스트 관문 (인터셉터)

게스트 단계의 Cloudflare Turnstile 확인은 여기 한 곳에서 한다 (app/core/turnstile.py). GUEST_ENABLED일 때 아래 요청은
X-Turnstile-Token 헤더의 토큰이 확인을 통과해야 라우트에 닿는다. 꺼져 있으면 확인하지 않는다.

| 게스트 단계 | 요청 |
|---|---|
| 이름 찾기 | POST /v1/guests/lookup |
| 생성 | POST /v1/guests |
| 자기 삭제 | DELETE /v1/guests/me |

- 토큰이 없거나 2048자를 넘거나 통과하지 못하거나 이미 받은 토큰이면 403, 확인할 수 없으면 503. 도메인 에러 JSON
  (GuestVerificationFailedError, GuestServiceUnavailableError)으로 답한다
- 순서는 요청 한도 → Turnstile → Kratos를 쓰는 일(identity 생성·삭제)이다. Turnstile은 입력 규칙·리소스 상태·
  이름 중복·게스트 수·게스트 JWT 판정보다 먼저다. 바깥의 RateLimitMiddleware가 먼저 센다

경로와 메서드는 라우터와 같은 기준(라우트 경로 정규식, get_route_path)으로 가린다.
CORS 안쪽에 둔다. 거절 응답에도 CORS 헤더가 붙고, preflight는 CORS가 답한다.

테스트: tests/domain/guest/test_turnstile.py, test_rate_limits.py
"""
import logging

from starlette._utils import get_route_path
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import compile_path
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import config as app_config
from app.core import turnstile
from app.core.error_handlers import DomainException, format_error_response
from app.domain.guest.exceptions import GuestServiceUnavailableError, GuestVerificationFailedError

logger = logging.getLogger(__name__)

TURNSTILE_TOKEN_HEADER = "x-turnstile-token"
TURNSTILE_TOKEN_MAX_LENGTH = 2048

# /v1 게스트 단계: (메서드, 라우트 경로)
V1_STEPS = (
    ("POST", "/v1/guests/lookup"),
    ("POST", "/v1/guests"),
    ("DELETE", "/v1/guests/me"),
)

_V1_STEP_ROUTES = [(method, compile_path(path)[0]) for method, path in V1_STEPS]


async def _verification_failure(request: Request) -> DomainException | None:
    """X-Turnstile-Token 헤더의 토큰을 확인한다. 통과하면 None"""
    token = request.headers.get(TURNSTILE_TOKEN_HEADER)
    if not token or len(token) > TURNSTILE_TOKEN_MAX_LENGTH:
        return GuestVerificationFailedError()
    try:
        passed = await turnstile.verify(token)
    except turnstile.TurnstileUnavailableError:
        logger.warning(f"Turnstile 확인 실패: {request.method} {request.url.path}", exc_info=True)
        return GuestServiceUnavailableError()
    return None if passed else GuestVerificationFailedError()


async def _v1_step_refusal(request: Request) -> Response | None:
    """/v1 게스트 단계의 Turnstile. 거절은 도메인 예외 핸들러와 같은 본문이다 (미들웨어에서는 예외 핸들러가 돌지 않는다).
    GUEST_ENABLED가 꺼져 있으면 확인하지 않는다 (라우트가 404로 답한다)
    """
    if not app_config.settings.GUEST_ENABLED:
        return None
    failure = await _verification_failure(request)
    if failure is None:
        return None
    error = format_error_response(failure, path=str(request.url.path), method=request.method)
    return JSONResponse(status_code=error.status_code, content=error.dict())


def _is_v1_step(scope: Scope) -> bool:
    """/v1 게스트 단계인지"""
    route_path = get_route_path(scope)
    return any(scope["method"] == method and path_regex.match(route_path) for method, path_regex in _V1_STEP_ROUTES)


class GuestGateMiddleware:
    """게스트 관문 (순수 ASGI)"""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = None
        if scope["type"] == "http" and _is_v1_step(scope):
            refusal = await _v1_step_refusal(Request(scope, receive))
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        await self.app(scope, receive, send)
