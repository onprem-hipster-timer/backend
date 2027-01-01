# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
#
# Copyright (c) 2026 Hipster Timer Project Contributors

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import internal, kratos_hooks
from app.api.v1 import api_router
from app.core.auth import AuthMiddleware
from app.core.config import settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import setup_logging
from app.db.keepalive import DatabaseKeepAliveTask
from app.db.session import init_db as init_db_sync, init_db_async  # 동기 및 비동기 방식
from app.mcp import server as mcp_server
from app.domain.holiday.tasks import HolidayBackgroundTask
from app.middleware.guest_gate import GuestGateMiddleware
from app.middleware.origin_verify import OriginVerifyMiddleware
from app.middleware.request_logger import RequestLoggerMiddleware
from app.ratelimit.cloudflare import get_cloudflare_manager, get_trusted_proxy_manager
from app.ratelimit.middleware import RateLimitMiddleware
from app.realtime.publisher import Publisher, as_after_commit_sink, create_publisher
from app.shared.uow import AfterCommitSink, set_after_commit_sink
from app.wakeup.waker import Waker, create_waker

logger = logging.getLogger(__name__)

# 전역 태스크 참조 (shutdown 시 정리)
holiday_task = HolidayBackgroundTask()
keepalive_task = DatabaseKeepAliveTask()
_asyncio_task: asyncio.Task | None = None
_keepalive_asyncio_task: asyncio.Task | None = None
_publisher: Publisher | None = None
_waker: Waker | None = None


def route_after_commit(publisher: Publisher, waker: Waker) -> AfterCommitSink:
    """커밋 후 큐의 kick 항목은 waker로, 나머지는 publisher로 넘기는 sink"""
    publish = as_after_commit_sink(publisher)

    def sink(item: dict) -> None:
        if "kick" in item:
            waker.kick(item["due_at"])
        else:
            publish(item)

    return sink


def record_consent_announcement() -> None:
    """예고한 다음 약관을 consent_announcement에 기록하고 커밋한다 (app/domain/consent/service.py record_announcement)"""
    from app.db.session import _session_manager
    from app.domain.consent.service import record_announcement

    with _session_manager.get_session() as session:
        if record_announcement(session) is not None:
            session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    FastAPI 라이프사이클 관리 (최신 권장 방식)
    
    yield 전: Startup
    yield 후: Shutdown
    
    이 패턴으로 startup/shutdown 로직 연결 가능
    """
    global _asyncio_task, _keepalive_asyncio_task, _publisher, _waker

    # ============ STARTUP ============
    logger.info("🌍 Starting FastAPI application")

    try:
        # 1. 로깅 설정
        setup_logging()

        # 1-1. Domain Event 핸들러 등록 (idempotent)
        from app.shared.messagebus import register_handlers
        register_handlers()
        logger.info("✅ Domain event handlers registered")

        # 1-1-1. 게스트를 받는 리소스의 호스트 등록 (app/domain/guest/host.py)
        from app.domain.meeting import guest_host
        guest_host.register()

        # 1-2. 실시간 publisher와 알림 waker를 커밋 후 큐의 sink로 연결
        _publisher = create_publisher(asyncio.get_running_loop())
        _waker = create_waker(asyncio.get_running_loop())
        set_after_commit_sink(route_after_commit(_publisher, _waker))
        logger.info("✅ Realtime publisher: %s", settings.REALTIME_BACKEND)

        # 2. Rate Limit status check
        if settings.RATE_LIMIT_ENABLED:
            logger.info("✅ Rate limiting is ENABLED")
        else:
            logger.warning("⚠️  Rate limiting is DISABLED")

        # 3. OIDC authentication status check
        if not settings.OIDC_ENABLED:
            logger.warning("")
            logger.warning("########################################################")
            logger.warning("#                                                      #")
            logger.warning("#   ⚠️  WARNING: OIDC authentication is DISABLED!      #")
            logger.warning("#                                                      #")
            logger.warning("#   All requests will use a mock test user:            #")
            logger.warning("#   - sub: test-user-id                                #")
            logger.warning("#   - email: test@example.com                          #")
            logger.warning("#                                                      #")
            logger.warning("#   Set OIDC_ENABLED=true for production!              #")
            logger.warning("#                                                      #")
            logger.warning("########################################################")
            logger.warning("")

        # 4. 동기 DB 초기화 (기존 코드 호환성)
        init_db_sync()
        logger.info("✅ Database tables initialized (sync)")

        # 5. 비동기 DB 초기화 (새로운 holiday 테이블)
        await init_db_async()
        logger.info("✅ Database tables initialized (async)")

        # 5-1. 예고한 다음 약관(CONSENT_NEXT_*)을 기록
        record_consent_announcement()

        # 6. 공휴일 배경 태스크 시작
        _asyncio_task = asyncio.create_task(holiday_task.run())
        logger.info("✅ Holiday background task scheduled")

        # 6-1. DB keep-alive 태스크 시작 (활성화된 경우에만)
        #      유휴 시 DB 자동 정지/연결 끊김 방지용
        if keepalive_task.enabled:
            _keepalive_asyncio_task = asyncio.create_task(keepalive_task.run())
            logger.info(
                "✅ DB keep-alive task scheduled (interval=%ds)",
                keepalive_task.interval_seconds,
            )
        else:
            logger.info("ℹ️  DB keep-alive disabled")

        # 6-2. 알림 waker 시작 (푸시를 켠 경우에만)
        if settings.push_enabled:
            await _waker.start()
            logger.info("✅ Notification waker started: %s", settings.NOTIFICATION_WAKER)
        else:
            logger.info("ℹ️  Web Push disabled")

        # 7. Cloudflare/Trusted Proxy 설정 초기화
        if settings.CF_ENABLED:
            cf_manager = get_cloudflare_manager()
            success = await cf_manager.initialize()
            if success:
                logger.info("✅ Cloudflare IP list initialized")
            else:
                logger.warning("⚠️  Failed to fetch Cloudflare IPs, will use Fail-Safe mode")
        elif settings.trusted_proxy_ips:
            trusted_manager = get_trusted_proxy_manager()
            trusted_manager.initialize()
            logger.info(f"✅ Trusted proxy IPs configured: {len(settings.trusted_proxy_ips)} entries")
        else:
            logger.info("ℹ️  No proxy configuration (direct connection mode)")

    except Exception as e:
        logger.error(f"❌ Startup failed: {str(e)}", exc_info=True)
        raise

    # ============ APP 실행 중... ============
    # MCP 서버의 SDK 앱과 세션 관리자 (app/mcp/server.py)
    async with mcp_server.run():
        yield

    # ============ SHUTDOWN ============
    logger.info("🛑 Shutting down FastAPI application")

    try:
        # 1. 백그라운드 태스크 정상 종료
        if _asyncio_task:
            holiday_task.is_running = False
            _asyncio_task.cancel()

            try:
                await _asyncio_task
            except asyncio.CancelledError:
                logger.info("✅ Holiday background task stopped")

        # 2. DB keep-alive 태스크 정상 종료
        if _keepalive_asyncio_task:
            keepalive_task.is_running = False
            _keepalive_asyncio_task.cancel()

            try:
                await _keepalive_asyncio_task
            except asyncio.CancelledError:
                logger.info("✅ DB keep-alive task stopped")

        # 3. 알림 waker 정지
        if _waker:
            await _waker.stop()

        # 4. 실시간 publisher 해제
        if _publisher:
            set_after_commit_sink(None)
            _publisher.close()

    except Exception as e:
        logger.error(f"Error during shutdown: {str(e)}", exc_info=True)

    logger.info("✅ FastAPI application shutdown complete")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION if settings.ENVIRONMENT != "production" else None,
    lifespan=lifespan,
    # API 문서 설정 (빈 문자열이면 비활성화 - FastAPI 공식 문서 권장 방식)
    openapi_url=settings.OPENAPI_URL or None,
    docs_url=settings.DOCS_URL or None,
    redoc_url=settings.REDOC_URL or None,
)

# Exception Handler 등록
register_exception_handlers(app)

# Guest Gate - CORS 안쪽(가장 안쪽). 게스트 단계의 Turnstile 확인을 한다
#   (app/middleware/guest_gate.py). 게스트 단계는 바깥의 RateLimitMiddleware가 먼저 센다
#   CORS 안쪽이라 거절 응답에도 CORS 헤더가 붙고, preflight는 CORS가 먼저 답한다
app.add_middleware(GuestGateMiddleware)

# CORS 설정 (환경변수로 주입 가능)
# 주의: allow_origins=["*"]와 allow_credentials=True는 호환되지 않음
# origin을 특정 도메인으로 설정해야 credentials를 True로 사용 가능
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.CORS_ALLOW_CREDENTIALS,
    allow_methods=settings.cors_methods,
    allow_headers=settings.cors_headers,
    expose_headers=["Date"],  # 웹 클라이언트가 서버 시각을 읽는다
)

# Middleware 등록 (순서 중요: 아래에서 위로 실행됨 - 마지막 등록이 가장 먼저 실행)
# 1. Request Logger
app.add_middleware(RequestLoggerMiddleware)

# 2. Rate Limit - 인증된 사용자 정보(request.state.current_user)를 활용
# 항상 미들웨어 추가 (내부에서 settings.RATE_LIMIT_ENABLED 체크하여 비활성화 시 바로 통과)
# 조건부 추가 시 Python 모듈 캐싱으로 인해 테스트에서 동적 활성화가 불가능함
app.add_middleware(RateLimitMiddleware)

# 3. Auth - 가장 먼저 실행되어 request.state.current_user 설정
#    RateLimitMiddleware와 엔드포인트에서 중복 토큰 검증 없이 재사용
app.add_middleware(AuthMiddleware)

# 4. Origin Verify - 가장 바깥. 프록시를 건너뛴 요청(HTTP, WebSocket)을 다른 처리 전에 403으로 거부
#    ORIGIN_VERIFY_HEADER/SECRET 미설정 시 비활성, /health는 예외(startup probe)
app.add_middleware(OriginVerifyMiddleware)

# API Router 등록 (REST + GraphQL + WebSocket 모두 포함)
app.include_router(api_router)

# 내부 작업 (/internal/*). 스케줄러가 엔드포인트마다 정한 토큰으로 호출한다
app.include_router(internal.router)
# Kratos 훅 수신 (/internal/kratos/hooks/*). 게스트를 켠 Kratos가 Bearer 토큰으로 호출한다. GUEST_ENABLED가 꺼져 있으면 404
app.include_router(kratos_hooks.router)
# MCP 서버 (/mcp, 보호 리소스 메타데이터). MCP_RESOURCE가 비어 있으면 404
app.include_router(mcp_server.router)


# Health Check 엔드포인트 (인증 불필요, 로드밸런서/컨테이너 오케스트레이션용)
@app.get("/health", tags=["Health"])
def health_check():
    content: dict = {
        "status": "healthy",

        "license_notice": (
            "This project is an open-source software derived from "
            "https://github.com/onprem-hipster-timer/backend and is licensed under "
            "the Mozilla Public License Version 2.0 (MPL 2.0). "
            "Any violation of the license terms may result in severe legal consequences. "
            "DO NOT REMOVE OR ALTER THIS NOTICE."
        ),

        "source_origin": "https://github.com/onprem-hipster-timer/backend",

        "󠁔󠁨󠁩󠁳󠀠󠁰󠁲󠁯󠁪󠁥󠁣󠁴󠀠󠁩󠁳󠀠󠁡󠁮󠀠󠁯󠁰󠁥󠁮󠀭󠁳󠁯󠁵󠁲󠁣󠁥󠀠󠁳󠁯󠁦󠁴󠁷󠁡󠁲󠁥󠀠󠁤󠁥󠁲󠁩󠁶󠁥󠁤󠀠󠁦󠁲󠁯󠁭󠀠󠁨󠁴󠁴󠁰󠁳󠀺󠀯󠀯󠁧󠁩󠁴󠁨󠁵󠁢󠀮󠁣󠁯󠁭󠀯󠁯󠁮󠁰󠁲󠁥󠁭󠀭󠁨󠁩󠁰󠁳󠁴󠁥󠁲󠀭󠁴󠁩󠁭󠁥󠁲󠀯󠁢󠁡󠁣󠁫󠁥󠁮󠁤󠀠󠁡󠁮󠁤󠀠󠁩󠁳󠀠󠁬󠁩󠁣󠁥󠁮󠁳󠁥󠁤󠀠󠁵󠁮󠁤󠁥󠁲󠀠󠁴󠁨󠁥󠀠󠁍󠁯󠁺󠁩󠁬󠁬󠁡󠀠󠁐󠁵󠁢󠁬󠁩󠁣󠀠󠁌󠁩󠁣󠁥󠁮󠁳󠁥󠀠󠁖󠁥󠁲󠁳󠁩󠁯󠁮󠀠󠀲󠀮󠀰󠀠󠀨󠁍󠁐󠁌󠀠󠀲󠀮󠀰󠀩󠀮󠀠󠁁󠁮󠁹󠀠󠁶󠁩󠁯󠁬󠁡󠁴󠁩󠁯󠁮󠀠󠁯󠁦󠀠󠁴󠁨󠁥󠀠󠁬󠁩󠁣󠁥󠁮󠁳󠁥󠀠󠁴󠁥󠁲󠁭󠁳󠀠󠁭󠁡󠁹󠀠󠁲󠁥󠁳󠁵󠁬󠁴󠀠󠁩󠁮󠀠󠁳󠁥󠁶󠁥󠁲󠁥󠀠󠁬󠁥󠁧󠁡󠁬󠀠󠁣󠁯󠁮󠁳󠁥󠁱󠁵󠁥󠁮󠁣󠁥󠁳󠀮󠀠󠁄󠁏󠀠󠁎󠁏󠁔󠀠󠁒󠁅󠁍󠁏󠁖󠁅󠀠󠁏󠁒󠀠󠁁󠁌󠁔󠁅󠁒󠀠󠁔󠁈󠁉󠁓󠀠󠁎󠁏󠁔󠁉󠁃󠁅󠀮security_notice": (
            "The project maintainers are independent from the service provider hosting this instance. "
            "Infrastructure security and configuration are the sole responsibility of the hosting provider. "
            "For software-specific security policies and vulnerability reporting, please strictly follow: "
            "https://github.com/onprem-hipster-timer/backend?tab=security-ov-file"
        )
    }

    if settings.ENVIRONMENT != "production":
        content["version"] = settings.APP_VERSION
        content["environment"] = settings.ENVIRONMENT

    return JSONResponse(status_code=200, content=content)
