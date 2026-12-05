"""
Rate Limit Middleware

FastAPI 미들웨어로 /v1/* 요청과 MCP 서버 경로(MCP_AUDIENCE를 넣었을 때)에 레이트 리밋 적용
"""
import logging

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import JSONResponse

from app.core import config as app_config
from app.core.auth.mcp import MCP_PATH
from app.ratelimit.cloudflare import get_real_client_ip
from app.ratelimit.config import get_rule_for_request
from app.ratelimit.limiter import get_limiter
from app.ratelimit.storage.base import RateLimitResult

logger = logging.getLogger(__name__)


def rate_limited_response(result: RateLimitResult) -> JSONResponse:
    """한도를 넘은 요청의 429 응답"""
    return JSONResponse(
        status_code=429,
        content={
            "detail": "요청 한도를 초과했습니다. 잠시 후 다시 시도해주세요.",
            "retry_after": result.reset_after,
        },
        headers={
            "Retry-After": str(result.reset_after),
            "X-RateLimit-Limit": str(result.max_requests),
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Reset": str(result.reset_after),
        },
    )


async def client_ip_key(request: Request) -> str:
    """
    클라이언트 IP 식별자 ("ip:{주소}")

    프록시 설정:
    - CF_ENABLED=True: Cloudflare IP 검증 후 CF-Connecting-IP 사용
    - TRUSTED_PROXY_IPS 설정: 해당 IP에서 오는 X-Forwarded-For 신뢰
    - 그 외: request.client.host 직접 사용
    """
    # ORIGIN_VERIFY_HEADER가 설정되어 있으면 해당 헤더 값 전달
    origin_verify_header = None
    if app_config.settings.ORIGIN_VERIFY_HEADER:
        origin_verify_header = request.headers.get(app_config.settings.ORIGIN_VERIFY_HEADER)

    client_ip = await get_real_client_ip(
        request_client_host=request.client.host if request.client else None,
        cf_connecting_ip=request.headers.get("CF-Connecting-IP"),
        x_forwarded_for=request.headers.get("X-Forwarded-For"),
        origin_verify_header=origin_verify_header,
    )

    return f"ip:{client_ip}"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """
    레이트 리밋 미들웨어
    
    처리 흐름:
    1. 요청 경로가 /v1/*이나 MCP 서버 경로인지 확인
    2. 경로에 맞는 규칙 찾기
    3. 사용자 식별 (Authorization 헤더 -> sub 또는 Client IP, 규칙이 per_ip면 항상 Client IP)
    4. 레이트 리밋 체크
    5. 초과 시 429 응답, 허용 시 X-RateLimit-* 헤더 추가
    """

    async def dispatch(
            self,
            request: Request,
            call_next: RequestResponseEndpoint,
    ) -> Response:
        # 레이트 리밋 비활성화 시 바로 통과
        if not app_config.settings.RATE_LIMIT_ENABLED:
            return await call_next(request)

        path = request.url.path
        method = request.method

        # /v1/* 경로와 MCP 서버 경로만 레이트 리밋 적용
        if not (path.startswith("/v1") or (path == MCP_PATH and app_config.settings.MCP_AUDIENCE)):
            return await call_next(request)

        # 규칙 찾기
        rule = get_rule_for_request(method, path)
        if not rule:
            # 매칭되는 규칙 없으면 레이트 리밋 미적용
            return await call_next(request)

        # 사용자 식별
        user_id = await self._get_user_id(request, per_ip=rule.per_ip)

        # 레이트 리밋 체크
        limiter = get_limiter()
        result = await limiter.check_and_record(user_id, method, rule)

        if not result.allowed:
            # 429 Too Many Requests
            logger.warning(
                f"Rate limit exceeded: user={user_id}, path={path}, "
                f"count={result.current_count}/{result.max_requests}"
            )
            return rate_limited_response(result)

        # 요청 처리
        response = await call_next(request)

        # 응답에 레이트 리밋 헤더 추가
        response.headers["X-RateLimit-Limit"] = str(result.max_requests)
        response.headers["X-RateLimit-Remaining"] = str(result.remaining)
        response.headers["X-RateLimit-Reset"] = str(result.reset_after)

        return response

    async def _get_user_id(self, request: Request, per_ip: bool = False) -> str:
        """
        사용자 식별자 추출
        
        우선순위:
        1. request.state.current_user (AuthMiddleware에서 설정됨 - 중복 검증 방지). per_ip면 건너뛴다
        2. Client IP 주소 (인증 없는 경우, 프록시 설정 고려. client_ip_key)
        """
        # AuthMiddleware에서 이미 검증된 사용자 정보 사용
        if not per_ip and hasattr(request.state, 'current_user') and request.state.current_user:
            return request.state.current_user.sub

        return await client_ip_key(request)
