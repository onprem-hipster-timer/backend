# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
#
# Copyright (c) 2026 Hipster Timer Project Contributors

import logging
import re
import unicodedata
from typing import Literal, Self
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode
from pydantic import AwareDatetime, ConfigDict, Field, field_validator, model_validator
from pydantic_settings import BaseSettings

logger = logging.getLogger(__name__)

# OIDC_JWT_ALGORITHMS에 넣을 수 있는 서명 알고리즘
OIDC_JWT_ALGORITHM_CHOICES = ("RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "ML-DSA-44", "ML-DSA-65", "ML-DSA-87")

# scope 이름 하나의 문법 (RFC 6749 3.3 scope-token에서 쉼표를 뺀 것. 인증 서버는 쉼표로 scope 목록을 나눈다)
_SCOPE_TOKEN = re.compile(r"[\x21\x23-\x2B\x2D-\x5B\x5D-\x7E]+")
# 인증 서버가 따로 다루어 MCP scope 이름으로 쓸 수 없는 scope
_RESERVED_SCOPES = ("openid", "offline", "offline_access")
# PUSH_ENDPOINT_ALLOWED_HOSTS의 항목 하나 (소문자 호스트 이름, 앞에 *.을 붙일 수 있다)
_HOST_LABEL = r"[a-z0-9]([a-z0-9-]*[a-z0-9])?"
_ALLOWED_HOST = re.compile(rf"(\*\.)?{_HOST_LABEL}(\.{_HOST_LABEL})*")
# MCP scope 설정의 이름. 읽기·쓰기·공개 범위 순서 (Settings.mcp_scopes)
MCP_SCOPE_SETTINGS = ("MCP_READ_SCOPE", "MCP_WRITE_SCOPE", "MCP_VISIBILITY_SCOPE")
# realtime Worker를 부르는 토큰을 받는 데 필요한 설정
REALTIME_WORKER_SETTINGS = (
    "REALTIME_WORKER_CLIENT_ID", "REALTIME_WORKER_CLIENT_SECRET", "REALTIME_WORKER_AUDIENCE", "OIDC_ISSUER_URL",
)
# 서버끼리 부르는 토큰의 audience 설정 (Settings.validate_service_audiences)
SERVICE_AUDIENCE_SETTINGS = ("REALTIME_WORKER_AUDIENCE", "NOTIFICATION_DISPATCH_JWT_AUDIENCE")


def _require_http_url(name: str, value: str) -> None:
    """value가 공백·제어 문자 없는 http(s) 주소가 아니면 ValueError (클라이언트가 그 주소를 링크로 그린다)"""
    if any(c.isspace() or unicodedata.category(c).startswith("C") for c in value):
        raise ValueError(f"{name}에는 공백이나 제어 문자를 넣을 수 없습니다")
    url = urlsplit(value)
    if url.scheme.lower() not in ("http", "https") or not url.netloc:
        raise ValueError(f"{name}은 http:// 또는 https:// 주소여야 합니다")


def _vapid_public_key(private_key: str) -> str | None:
    """VAPID 개인 키와 짝인 공개 키(패딩 없는 URL-safe Base64). 읽을 수 없는 개인 키면 None"""
    try:
        public_key = Vapid02.from_string(private_key).public_key
        return b64urlencode(public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
    except ValueError:
        return None


class Settings(BaseSettings):
    """애플리케이션 설정"""

    # 환경 설정
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"

    # 애플리케이션
    APP_NAME: str = "onperm-hipster-timer-backend"
    APP_VERSION: str = "dev"
    DEBUG: bool = True

    # 데이터베이스
    DATABASE_URL: str = "sqlite:///./schedule.db"
    TEST_DATABASE_URL: str | None = None  # 테스트용 데이터베이스 URL
    POOL_SIZE: int = 5
    MAX_OVERFLOW: int = 10
    DB_POOL_PRE_PING: bool = True  # 연결 유효성 검사 (PostgreSQL 권장)
    DB_POOL_RECYCLE: int = 3600  # 연결 재활용 시간 (초, PostgreSQL 권장)
    # DB Keep-Alive: 유휴 시 DB가 일시 정지/연결이 끊기는 것을 막기 위해
    # 주기적으로 가벼운 쿼리(SELECT 1)를 실행. 0 이하면 비활성화.
    # (예: 무료 호스팅 DB의 유휴 자동 정지 방지)
    DB_KEEPALIVE_INTERVAL_SECONDS: int = 0  # 주기(초), 0 이하면 비활성화

    # 로깅
    LOG_LEVEL: str = "INFO"

    # API 문서 (DOCS_ENABLED=False로 모든 문서 비활성화)
    DOCS_ENABLED: bool = True  # 모든 API 문서 비활성화 마스터 스위치 (Swagger, ReDoc, GraphQL Sandbox 포함)
    OPENAPI_URL: str = "/openapi.json"  # OpenAPI 스키마 URL (빈 문자열이면 비활성화)
    DOCS_URL: str = "/docs"  # Swagger UI URL (빈 문자열이면 비활성화)
    REDOC_URL: str = "/redoc"  # ReDoc URL (빈 문자열이면 비활성화)

    # GraphQL
    GRAPHQL_ENABLE_PLAYGROUND: bool = True  # 개발 환경에서만 True
    GRAPHQL_ENABLE_INTROSPECTION: bool = True  # 개발 환경에서만 True

    # 이용약관·개인정보처리방침 시행일. 바꾸면 모든 사용자에게 다시 동의를 받는다.
    CONSENT_VERSION: str = "2026-11-19"
    # True면 현재 버전에 동의하지 않은 사용자는 프로필 조회·동의 기록 외의 인증 요청이 428
    # (게스트는 동의 기록·자기 삭제 외의 게스트 경로가 428)
    CONSENT_ENFORCED: bool = True
    # 다음 약관 예고. CONSENT_NEXT_EFFECTIVE_AT(시간대 포함 ISO-8601)부터 동의할 버전이 CONSENT_NEXT_VERSION으로 바뀐다
    # (CONSENT_NEXT_REQUIRES_RECONSENT가 False면 바뀌지 않고 알리기만 한다). 그 전에는 프로필 응답의 consent_notice로 알린다
    CONSENT_NEXT_VERSION: str | None = None
    CONSENT_NEXT_EFFECTIVE_AT: AwareDatetime | None = None
    CONSENT_NEXT_URL: str | None = None  # 바뀐 문서(또는 변경 내역) 주소. http(s)만 받는다
    CONSENT_NEXT_REQUIRES_RECONSENT: bool = True
    CONSENT_NEXT_MESSAGE: str | None = Field(default=None, max_length=1000)  # 운영자가 쓴 안내 문구. 그대로 내보낸다

    # 회원 탈퇴. 신청하면 휴면이 되고, 이 기간이 지난 뒤 다음 파기 실행(하루 한 번)이 데이터를 지운다
    ACCOUNT_DELETION_GRACE_DAYS: int = 3
    # 가입 뒤 이 시간이 지나도 이메일을 인증하지 않은 Kratos identity는 계정 정리 때 지운다
    UNVERIFIED_SIGNUP_RETENTION_HOURS: int = 24
    # POST /internal/accounts/purge의 X-Purge-Token 값. 비어 있으면 그 엔드포인트는 404
    ACCOUNT_PURGE_TOKEN: str = ""

    # 국경일 정보 API (한국천문연구원)
    HOLIDAY_API_BASE_URL: str = "https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService"
    HOLIDAY_API_SERVICE_KEY: str = ""  # 공공데이터포털에서 발급받은 ServiceKey

    # OIDC 인증 설정
    # 토큰에는 schema_id 클레임(Kratos identity schema id)이 있어야 한다. 없거나 빈 문자열·문자열이 아니면 401
    OIDC_ENABLED: bool = True  # False로 설정하면 인증 비활성화 (개발/테스트용)
    OIDC_ISSUER_URL: str = ""  # 예: https://accounts.google.com, https://your-keycloak/realms/your-realm
    OIDC_AUDIENCE: str = ""  # Client ID (Access Token의 aud 클레임과 매칭)
    OIDC_DISCOVERY_URL: str | None = None  # 기본: OIDC_ISSUER_URL/.well-known/openid-configuration
    OIDC_JWKS_CACHE_TTL_SECONDS: int = 3600  # JWKS 캐시 TTL (기본 1시간)
    # 받는 토큰 서명 알고리즘 (콤마 구분, OIDC_JWT_ALGORITHM_CHOICES 중에서). 비었거나 모르는 이름이 있으면 기동 실패
    OIDC_JWT_ALGORITHMS: str = "RS256,RS384,RS512,ES256,ES384,ES512"

    # MCP 서버의 공개 주소(resource, RFC 8707·RFC 9728). 쿼리·fragment·끝 슬래시 없이 쓴다. aud에 이 값이 있는 토큰은 MCP 경로(app/core/auth/mcp.py)에서만 받고 그 밖의 경로에서는 401이다.
    # 비어 있으면 MCP 경로는 404이고 그 밖의 동작은 바뀌지 않는다. OIDC_AUDIENCE·KRATOS_HOOK_JWT_AUDIENCE와 달라야 한다
    MCP_RESOURCE: str = ""
    # MCP 토큰의 scope 이름. MCP 경로는 읽기 scope가 있어야 하고, 쓰기 세션은 쓰기 scope까지 있어야 한다.
    # 공개 범위 도구(set_visibility)는 쓰기 scope 대신 공개 범위 scope를 요구한다
    MCP_READ_SCOPE: str = "mcp:read"
    MCP_WRITE_SCOPE: str = "mcp:write"
    MCP_VISIBILITY_SCOPE: str = "mcp:visibility"
    # 사용자가 약관 동의·탈퇴 취소를 하는 앱의 주소. 계정 상태 도구 오류의 hint에 넣는다(app/mcp/common/hint.py).
    # 비우면 넣지 않는다. http(s)만 받는다
    MCP_APP_URL: str = ""

    # 인증 서버의 관리 API (/identity/ 주소). 탈퇴 때 세션 폐기·identity 삭제에 쓰며, 비어 있으면 호출하지 않는다
    HIPSTER_TIMER_AUTH_ADMIN_URL: str = ""  # 예: https://auth.example.com/identity/
    # admin API 호출 토큰 (app/core/kratos_admin.py). HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID를 설정하면 admin 요청마다 OIDC_ISSUER_URL
    # discovery의 token_endpoint에서 client_credentials로 받은 토큰을 Authorization: Bearer로 싣는다. 비어 있으면 헤더 없이 부른다.
    # 셋 중 하나를 설정하면 셋 모두와 OIDC_ISSUER_URL이 있어야 기동한다
    HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID: str = ""
    HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET: str = ""
    HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE: str = ""

    # 게스트 계정 (docs/guides/guest.ko.md, https://onprem-hipster-timer.github.io/auth/features/guest/). 끄면 게스트 엔드포인트와
    # Kratos 훅 엔드포인트는 404이고, 게스트 schema의 토큰은 모든 경로에서 거부된다 (켜고 끄는 것과 상관없이
    # 토큰에는 schema_id 클레임이 있어야 한다)
    GUEST_ENABLED: bool = False
    KRATOS_GUEST_SCHEMA_ID: str = "guest"  # Kratos의 게스트 identity schema id (JWT schema_id 클레임과 비교)
    # /internal/kratos/hooks/*는 Authorization: Bearer <JWT>로 호출을 확인한다 (app/api/kratos_hooks.py). 발급자와 서명 키는
    # 회원 토큰과 같고, aud에 KRATOS_HOOK_JWT_AUDIENCE가 있고 sub가 KRATOS_HOOK_JWT_SUBJECTS(콤마 구분) 중 하나여야 한다.
    # KRATOS_HOOK_JWT_AUDIENCE는 OIDC_AUDIENCE와 달라야 한다 (훅 토큰과 회원·게스트 토큰을 aud로 가른다)
    KRATOS_HOOK_JWT_AUDIENCE: str = ""
    KRATOS_HOOK_JWT_SUBJECTS: str = ""
    # Cloudflare Turnstile. 게스트 단계의 X-Turnstile-Token 토큰을 이 비밀 키로 확인한다 (app/middleware/guest_gate.py).
    # 게스트를 켜면 필요하다
    TURNSTILE_SECRET_KEY: str = ""
    TURNSTILE_VERIFY_URL: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"

    # 실시간 전달 (docs/development/realtime-adapter.ko.md)
    REALTIME_BACKEND: Literal["inprocess", "cloudflare"] = "inprocess"  # inprocess: /v1/ws/timers 연결로 전달, cloudflare: realtime Worker로 push
    REALTIME_PUSH_URL: str = ""  # cloudflare: Worker의 push 엔드포인트 (예: https://api.example.com/realtime/push)
    # backend가 realtime Worker를 부를 때 싣는 토큰을 받는 클라이언트 (app/realtime/worker_client.py). OIDC_ISSUER_URL discovery의
    # token_endpoint에서 client_credentials로 받는다. AUDIENCE는 Worker의 BACKEND_JWT_AUDIENCE와 같은 값이고,
    # Worker의 BACKEND_JWT_SUBJECTS에 CLIENT_ID가 있어야 한다
    REALTIME_WORKER_CLIENT_ID: str = ""
    REALTIME_WORKER_CLIENT_SECRET: str = ""
    REALTIME_WORKER_AUDIENCE: str = ""  # 다른 audience 설정과 달라야 한다

    # Web Push (app/webpush/). VAPID 세 값 중 하나라도 비어 있으면 푸시 기능이 꺼진다. 키는 scripts/generate_vapid_keys.py로 만든다
    VAPID_PUBLIC_KEY: str = ""  # 브라우저가 구독할 때 쓰는 공개 키 (GET /v1/push/config로 알린다)
    VAPID_PRIVATE_KEY: str = ""  # 공개 키와 짝인 개인 키
    VAPID_SUBJECT: str = ""  # 푸시 서버가 운영자에게 연락할 주소. mailto: 주소나 https 주소
    # 구독 endpoint로 받는 푸시 서버 호스트 (콤마 구분). *.으로 시작하면 그 아래의 모든 호스트
    PUSH_ENDPOINT_ALLOWED_HOSTS: str = (
        "fcm.googleapis.com,updates.push.services.mozilla.com,*.push.apple.com,*.notify.windows.com"
    )
    PUSH_SUBSCRIPTION_LIMIT: int = Field(default=20, ge=1)  # 사용자당 구독 수. 넘으면 가장 오래 등록되지 않은 구독부터 지운다
    # 받는 사람마다 한 시간에 보내는 즉시 알림(친구 요청·수락) 수. 넘은 알림은 보내지 않는다
    NOTIFICATION_INSTANT_HOURLY_LIMIT: int = Field(default=20, ge=1)
    # 알림 발송을 깨우는 방식 (app/wakeup/waker.py). inprocess: 이 프로세스의 태스크가 시각에 맞춰 보낸다,
    # external: 밖의 예약 서비스가 POST /internal/notifications/dispatch를 부른다
    NOTIFICATION_WAKER: Literal["inprocess", "external"] = "inprocess"
    # external: 다음에 보낼 시각을 알릴 예약 서비스의 주소 (REALTIME_WORKER_*의 토큰을 싣는다). 비어 있으면 알리지 않는다
    NOTIFICATION_WAKE_URL: str = ""
    # POST /internal/notifications/dispatch를 부르는 토큰 (app/api/internal.py). 발급자와 서명 키는 회원 토큰과 같고, aud에
    # NOTIFICATION_DISPATCH_JWT_AUDIENCE가 있고 sub가 NOTIFICATION_DISPATCH_JWT_SUBJECTS(콤마 구분) 중 하나여야 한다.
    # 둘 중 하나라도 비어 있으면 그 엔드포인트는 404. NOTIFICATION_DISPATCH_JWT_AUDIENCE는 다른 audience 설정과 달라야 한다
    NOTIFICATION_DISPATCH_JWT_AUDIENCE: str = ""
    NOTIFICATION_DISPATCH_JWT_SUBJECTS: str = ""
    APP_BASE_URL: str = ""  # 알림을 눌렀을 때 열 프런트 주소. http(s)만 받는다. 푸시를 켜면 필요하다

    # Rate Limit 설정
    RATE_LIMIT_ENABLED: bool = True  # False로 설정하면 레이트 리밋 비활성화
    RATE_LIMIT_DEFAULT_WINDOW: int = 60  # 기본 윈도우 크기 (초)
    RATE_LIMIT_DEFAULT_REQUESTS: int = 60  # 기본 최대 요청 수

    # WebSocket Rate Limit 설정
    WS_RATE_LIMIT_ENABLED: bool = True  # WebSocket 레이트 리밋 활성화
    WS_CONNECT_WINDOW: int = 60  # 연결 제한 윈도우 (초)
    WS_CONNECT_MAX: int = 10  # 윈도우 내 최대 연결 횟수

    # 프록시 설정
    PROXY_FORCE: bool = False  # 프록시/Cloudflare 경유 강제 (request.client.host 기준으로 프록시가 아니면 차단)

    # Cloudflare 프록시 설정
    CF_ENABLED: bool = False  # Cloudflare 프록시 사용 여부 (True: CF-Connecting-IP 헤더 신뢰)
    CF_IP_CACHE_TTL: int = 86400  # Cloudflare IP 목록 캐시 TTL (초, 기본 24시간)

    # Trusted Proxy 설정
    TRUSTED_PROXY_IPS: str = ""  # 신뢰할 프록시 IP 목록 (콤마 구분, CIDR 지원, 예: "127.0.0.1,10.0.0.0/8")

    # Origin 검증 설정 (모든 프록시에서 사용 가능)
    ORIGIN_VERIFY_HEADER: str = ""  # Origin 검증용 커스텀 헤더 이름 (예: "X-Origin-Verify")
    ORIGIN_VERIFY_SECRET: str = ""  # 프록시에서 설정한 비밀 키 (Cloudflare Transform Rules, Nginx 등)

    # CORS 설정
    CORS_ALLOWED_ORIGINS: str = "http://localhost:3000,http://localhost:8000,http://127.0.0.1:3000,http://127.0.0.1:8000,ws://localhost:8000,ws://127.0.0.1:8000"  # 허용할 origin (콤마로 구분, 예: "http://localhost:3000,https://example.com,wss://example.com")
    CORS_ALLOW_CREDENTIALS: bool = False  # 자격 증명(쿠키 등) 허용 여부 (origin이 "*"일 때는 False여야 함)
    CORS_ALLOW_METHODS: str = "*"  # 허용할 HTTP 메서드 (콤마로 구분, 예: "GET,POST,PUT,DELETE")
    CORS_ALLOW_HEADERS: str = "*"  # 허용할 헤더 (콤마로 구분)

    model_config = ConfigDict(
        env_file=".env",
        case_sensitive=True,
    )

    @field_validator(
        "CONSENT_NEXT_VERSION", "CONSENT_NEXT_EFFECTIVE_AT", "CONSENT_NEXT_URL", "CONSENT_NEXT_MESSAGE", mode="before"
    )
    @classmethod
    def blank_consent_next_is_unset(cls, value):
        """빈 값과 공백만 있는 값은 설정하지 않은 것으로 본다 (환경 변수를 비워 예고를 끈다)"""
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("CONSENT_NEXT_VERSION", "CONSENT_NEXT_URL", mode="before")
    @classmethod
    def strip_consent_next(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("CONSENT_NEXT_EFFECTIVE_AT", mode="before")
    @classmethod
    def consent_next_effective_at_is_iso(cls, value):
        """숫자(유닉스 시각)는 받지 않는다. 시간대를 포함한 ISO-8601만 받는다"""
        if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\s*[+-]?\d+(\.\d*)?\s*", value)):
            raise ValueError("CONSENT_NEXT_EFFECTIVE_AT은 시간대를 포함한 ISO-8601 시각이어야 합니다 (예: 2027-01-01T00:00:00+09:00)")
        return value

    @model_validator(mode="after")
    def validate_consent_next(self) -> Self:
        """다음 약관 예고 설정이 맞지 않으면 기동 실패"""
        if (self.CONSENT_NEXT_VERSION is None) != (self.CONSENT_NEXT_EFFECTIVE_AT is None):
            raise ValueError("CONSENT_NEXT_VERSION과 CONSENT_NEXT_EFFECTIVE_AT은 함께 설정해야 합니다")
        if self.CONSENT_NEXT_VERSION is None:
            if self.CONSENT_NEXT_URL is not None or self.CONSENT_NEXT_MESSAGE is not None:
                raise ValueError("CONSENT_NEXT_URL과 CONSENT_NEXT_MESSAGE는 CONSENT_NEXT_VERSION과 함께 설정해야 합니다")
            return self
        if self.CONSENT_NEXT_VERSION == self.CONSENT_VERSION:
            raise ValueError("CONSENT_NEXT_VERSION은 CONSENT_VERSION과 달라야 합니다")
        if self.CONSENT_NEXT_URL is not None:
            _require_http_url("CONSENT_NEXT_URL", self.CONSENT_NEXT_URL)
        return self

    @field_validator("MCP_APP_URL", mode="before")
    @classmethod
    def strip_mcp_app_url(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_mcp_app_url(self) -> Self:
        """MCP_APP_URL이 있는데 http(s) 주소가 아니면 기동 실패"""
        if self.MCP_APP_URL:
            _require_http_url("MCP_APP_URL", self.MCP_APP_URL)
        return self

    @model_validator(mode="after")
    def apply_production_defaults(self) -> Self:
        """프로덕션 환경 또는 DOCS_ENABLED=False일 때 문서 관련 설정 비활성화"""
        # DOCS_ENABLED=False면 모든 문서 비활성화
        if not self.DOCS_ENABLED:
            object.__setattr__(self, "OPENAPI_URL", "")
            object.__setattr__(self, "DOCS_URL", "")
            object.__setattr__(self, "REDOC_URL", "")
            object.__setattr__(self, "GRAPHQL_ENABLE_PLAYGROUND", False)
            object.__setattr__(self, "GRAPHQL_ENABLE_INTROSPECTION", False)

        if self.ENVIRONMENT == "production":
            # 프로덕션에서는 디버그 및 문서 관련 기능 비활성화
            object.__setattr__(self, "DEBUG", False)
            object.__setattr__(self, "OPENAPI_URL", "")
            object.__setattr__(self, "DOCS_URL", "")
            object.__setattr__(self, "REDOC_URL", "")
            object.__setattr__(self, "GRAPHQL_ENABLE_PLAYGROUND", False)
            object.__setattr__(self, "GRAPHQL_ENABLE_INTROSPECTION", False)

        # PROXY_FORCE=true일 때 ORIGIN_VERIFY 설정 없으면 경고
        if self.PROXY_FORCE and not (self.ORIGIN_VERIFY_HEADER and self.ORIGIN_VERIFY_SECRET):
            logger.warning(
                "⚠️  PROXY_FORCE=true이지만 ORIGIN_VERIFY_HEADER/SECRET이 설정되지 않았습니다. "
                "추가 보안을 위해 Origin 검증 헤더 설정을 권장합니다. "
                "(ORIGIN_VERIFY_HEADER, ORIGIN_VERIFY_SECRET)"
            )

        return self

    @model_validator(mode="after")
    def validate_realtime(self) -> Self:
        """프로덕션에서 cloudflare 모드인데 push 주소나 Worker 호출 토큰 설정이 없으면 기동 실패 (이벤트가 조용히 사라지지 않게)"""
        if self.ENVIRONMENT == "production" and self.REALTIME_BACKEND == "cloudflare":
            missing = [name for name in ("REALTIME_PUSH_URL", *REALTIME_WORKER_SETTINGS) if not getattr(self, name)]
            if missing:
                raise ValueError(f"REALTIME_BACKEND=cloudflare에는 {', '.join(missing)} 값이 필요합니다")
        return self

    @model_validator(mode="after")
    def validate_notification_waker(self) -> Self:
        """external 모드의 wake 주소가 http(s) 주소가 아니거나, 주소가 있는데 Worker 호출 토큰 설정이 없으면 기동 실패"""
        if self.NOTIFICATION_WAKER == "external" and self.NOTIFICATION_WAKE_URL:
            _require_http_url("NOTIFICATION_WAKE_URL", self.NOTIFICATION_WAKE_URL)
            missing = [name for name in REALTIME_WORKER_SETTINGS if not getattr(self, name)]
            if missing:
                raise ValueError(f"NOTIFICATION_WAKE_URL에는 {', '.join(missing)} 값이 필요합니다")
        return self

    @model_validator(mode="after")
    def validate_service_audiences(self) -> Self:
        """서버끼리 부르는 토큰의 audience가 다른 audience 설정과 같으면 기동 실패 (aud로 토큰의 쓰임새를 가른다)"""
        for name in SERVICE_AUDIENCE_SETTINGS:
            value = getattr(self, name)
            for other in ("OIDC_AUDIENCE", "KRATOS_HOOK_JWT_AUDIENCE", "MCP_RESOURCE", *SERVICE_AUDIENCE_SETTINGS):
                if value and other != name and value == getattr(self, other):
                    raise ValueError(f"{name}는 {other}와 달라야 합니다")
        return self

    @model_validator(mode="after")
    def validate_push(self) -> Self:
        """VAPID_SUBJECT·APP_BASE_URL·PUSH_ENDPOINT_ALLOWED_HOSTS의 형식이 맞지 않거나, 푸시를 켰는데 키가 짝이 아니거나 APP_BASE_URL이 없으면 기동 실패"""
        if self.VAPID_SUBJECT and (
                re.search(r"[\s<>]", self.VAPID_SUBJECT)
                or not re.fullmatch(r"mailto:[^@]+@[^@]+|https://[^/]+(/.*)?", self.VAPID_SUBJECT)
        ):
            raise ValueError("VAPID_SUBJECT는 공백과 꺾쇠 없는 mailto: 주소나 https:// 주소여야 합니다")
        if self.APP_BASE_URL:
            _require_http_url("APP_BASE_URL", self.APP_BASE_URL)
        invalid = [host for host in self.push_endpoint_allowed_hosts if not _ALLOWED_HOST.fullmatch(host)]
        if invalid:
            raise ValueError(
                f"PUSH_ENDPOINT_ALLOWED_HOSTS의 항목은 호스트 이름이거나 *.으로 시작하는 호스트 이름이어야 합니다 ({', '.join(invalid)})"
            )
        if not self.push_enabled:
            return self
        if self.VAPID_PUBLIC_KEY != _vapid_public_key(self.VAPID_PRIVATE_KEY):
            raise ValueError("VAPID_PUBLIC_KEY와 VAPID_PRIVATE_KEY는 짝이 맞는 키여야 합니다")
        if not self.APP_BASE_URL:
            raise ValueError("푸시를 켜려면(VAPID_*) APP_BASE_URL이 필요합니다")
        return self

    @model_validator(mode="after")
    def validate_oidc_jwt_algorithms(self) -> Self:
        """받는 토큰 서명 알고리즘이 비었거나 모르는 이름이 있으면 기동 실패"""
        algorithms = self.oidc_jwt_algorithms
        if not algorithms:
            raise ValueError("OIDC_JWT_ALGORITHMS에는 알고리즘이 하나 이상 있어야 합니다")
        unknown = [name for name in algorithms if name not in OIDC_JWT_ALGORITHM_CHOICES]
        if unknown:
            raise ValueError(
                f"OIDC_JWT_ALGORITHMS에 모르는 알고리즘이 있습니다 ({', '.join(unknown)}). "
                f"넣을 수 있는 값은 {', '.join(OIDC_JWT_ALGORITHM_CHOICES)}입니다"
            )
        return self

    @model_validator(mode="after")
    def validate_mcp(self) -> Self:
        """MCP scope 이름이 scope 문법(RFC 6749 3.3, 쉼표 제외)에 맞지 않거나 인증 서버가 따로 다루는 scope이거나 같으면, MCP resource가 다른 audience 설정과 같거나
        http(s) 절대 주소(쿼리·fragment·끝 슬래시·공백·큰따옴표·역슬래시 없음)가 아니면 기동 실패
        (aud로 MCP 토큰과 다른 토큰을 가르고, scope 이름과 MCP resource로 만든 메타데이터 주소는 WWW-Authenticate 헤더에 그대로 들어간다)
        """
        for name in MCP_SCOPE_SETTINGS:
            if not _SCOPE_TOKEN.fullmatch(getattr(self, name)):
                raise ValueError(f"{name}은 공백·쉼표·큰따옴표·역슬래시 없는 출력 가능한 ASCII 문자열이어야 합니다")
            if getattr(self, name) in _RESERVED_SCOPES:
                raise ValueError(f"{name}에는 {', '.join(_RESERVED_SCOPES)}를 쓸 수 없습니다")
        if len(set(self.mcp_scopes)) < len(MCP_SCOPE_SETTINGS):
            raise ValueError("MCP_READ_SCOPE, MCP_WRITE_SCOPE, MCP_VISIBILITY_SCOPE는 서로 달라야 합니다")
        if not self.MCP_RESOURCE:
            return self
        parts = urlsplit(self.MCP_RESOURCE)
        if (
                parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment
                or self.MCP_RESOURCE.endswith(("?", "#", "/")) or re.search(r'[\s"\\]', self.MCP_RESOURCE)
        ):
            raise ValueError("MCP_RESOURCE는 쿼리·fragment·끝 슬래시 없는 http(s) 절대 주소여야 합니다")
        for name in ("OIDC_AUDIENCE", "KRATOS_HOOK_JWT_AUDIENCE"):
            if self.MCP_RESOURCE == getattr(self, name):
                raise ValueError(f"MCP_RESOURCE는 {name}와 달라야 합니다")
        return self

    @model_validator(mode="after")
    def validate_kratos_admin_client(self) -> Self:
        """admin API 호출 토큰 설정이 일부만 있거나 발급자가 없으면 기동 실패 (admin 요청이 매번 실패하기 전에)"""
        client = {
            "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID": self.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID,
            "HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET": self.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET,
            "HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE": self.HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE,
        }
        if not any(client.values()):
            return self
        missing = [name for name, value in {**client, "OIDC_ISSUER_URL": self.OIDC_ISSUER_URL}.items() if not value]
        if missing:
            raise ValueError(f"인증 서버 관리 API 호출 토큰 설정에는 {', '.join(missing)} 값이 필요합니다")
        return self

    @model_validator(mode="after")
    def validate_guest(self) -> Self:
        """GUEST_ENABLED인데 Kratos 주소·훅 토큰 설정·Turnstile 비밀 키가 없으면 기동 실패 (게스트 생성·로그인·훅이 요청마다 실패하기 전에).
        훅 토큰은 회원 토큰과 같은 발급자로 확인하므로 OIDC_ISSUER_URL과, 훅 aud와 다른 OIDC_AUDIENCE가 있어야 한다
        """
        if not self.GUEST_ENABLED:
            return self
        required = {
            "HIPSTER_TIMER_AUTH_ADMIN_URL": self.HIPSTER_TIMER_AUTH_ADMIN_URL,
            "KRATOS_HOOK_JWT_AUDIENCE": self.KRATOS_HOOK_JWT_AUDIENCE,
            "KRATOS_HOOK_JWT_SUBJECTS": self.kratos_hook_jwt_subjects,
            "KRATOS_GUEST_SCHEMA_ID": self.KRATOS_GUEST_SCHEMA_ID,
            "TURNSTILE_SECRET_KEY": self.TURNSTILE_SECRET_KEY,
            "OIDC_ISSUER_URL": self.OIDC_ISSUER_URL,
            "OIDC_AUDIENCE": self.OIDC_AUDIENCE,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise ValueError(f"GUEST_ENABLED=true에는 {', '.join(missing)} 값이 필요합니다")
        if self.KRATOS_HOOK_JWT_AUDIENCE == self.OIDC_AUDIENCE:
            raise ValueError("KRATOS_HOOK_JWT_AUDIENCE는 OIDC_AUDIENCE와 달라야 합니다")
        return self

    @property
    def cors_origins(self) -> list[str]:
        """CORS_ALLOWED_ORIGINS를 리스트로 반환"""
        if self.CORS_ALLOWED_ORIGINS == "*":
            return ["*"]
        return [origin.strip() for origin in self.CORS_ALLOWED_ORIGINS.split(",") if origin.strip()]

    @property
    def cors_methods(self) -> list[str]:
        """CORS_ALLOW_METHODS를 리스트로 반환"""
        if self.CORS_ALLOW_METHODS == "*":
            return ["*"]
        return [method.strip() for method in self.CORS_ALLOW_METHODS.split(",") if method.strip()]

    @property
    def cors_headers(self) -> list[str]:
        """CORS_ALLOW_HEADERS를 리스트로 반환"""
        if self.CORS_ALLOW_HEADERS == "*":
            return ["*"]
        return [header.strip() for header in self.CORS_ALLOW_HEADERS.split(",") if header.strip()]

    @property
    def oidc_jwt_algorithms(self) -> list[str]:
        """OIDC_JWT_ALGORITHMS를 리스트로 반환"""
        return [name.strip() for name in self.OIDC_JWT_ALGORITHMS.split(",") if name.strip()]

    @property
    def mcp_scopes(self) -> tuple[str, ...]:
        """MCP 토큰의 scope 이름. 읽기·쓰기·공개 범위 순서"""
        return tuple(getattr(self, name) for name in MCP_SCOPE_SETTINGS)

    @property
    def kratos_hook_jwt_subjects(self) -> list[str]:
        """KRATOS_HOOK_JWT_SUBJECTS를 리스트로 반환"""
        return [subject.strip() for subject in self.KRATOS_HOOK_JWT_SUBJECTS.split(",") if subject.strip()]

    @property
    def notification_dispatch_jwt_subjects(self) -> list[str]:
        """NOTIFICATION_DISPATCH_JWT_SUBJECTS를 리스트로 반환"""
        return [subject.strip() for subject in self.NOTIFICATION_DISPATCH_JWT_SUBJECTS.split(",") if subject.strip()]

    @property
    def push_enabled(self) -> bool:
        """VAPID 설정 세 개가 모두 있으면 True"""
        return bool(self.VAPID_PUBLIC_KEY and self.VAPID_PRIVATE_KEY and self.VAPID_SUBJECT)

    @property
    def push_endpoint_allowed_hosts(self) -> list[str]:
        """PUSH_ENDPOINT_ALLOWED_HOSTS를 소문자 리스트로 반환"""
        return [host.strip().lower() for host in self.PUSH_ENDPOINT_ALLOWED_HOSTS.split(",") if host.strip()]

    @property
    def trusted_proxy_ips(self) -> list[str]:
        """TRUSTED_PROXY_IPS를 리스트로 반환"""
        if not self.TRUSTED_PROXY_IPS:
            return []
        return [ip.strip() for ip in self.TRUSTED_PROXY_IPS.split(",") if ip.strip()]


settings = Settings()
