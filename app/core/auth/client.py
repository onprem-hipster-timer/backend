"""
OIDC 클라이언트

joserfc를 사용한 OIDC discovery, JWKS 캐싱, JWT Access Token 검증.
이 서버는 OIDC Resource Server(Relying Party)로서 외부 Provider 발급 토큰을 검증한다.
"""
import asyncio
import logging
import time
from typing import Any

import httpx
from cachetools import TTLCache
from joserfc import jws, jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet
from joserfc.jws import JWSRegistry
from joserfc.jwt import JWTClaimsRegistry
from fastapi import HTTPException, status

from app.core.auth import mldsa
from app.core.config import settings

logger = logging.getLogger(__name__)

# 캐시에 없는 kid로 JWKS를 다시 받는 최소 간격(초). 이 간격 안의 모르는 kid는 캐시한 키로만 검증한다
JWKS_REFETCH_COOLDOWN_SECONDS = 30

# JWT 표준 클레임(exp/nbf/iat) 검증 레지스트리
_claims_registry = JWTClaimsRegistry()


def token_audiences(claims: dict[str, Any]) -> list[str]:
    """aud 클레임을 목록으로 (문자열 하나 또는 목록이다. 그 밖의 값은 빈 목록)"""
    aud = claims.get("aud")
    if isinstance(aud, str):
        return [aud]
    if isinstance(aud, list):
        return aud
    return []


def _jws_registry() -> JWSRegistry:
    """OIDC_JWT_ALGORITHMS만 받고, ML-DSA 서명 길이까지 읽는 JWS 레지스트리"""
    registry = JWSRegistry(algorithms=settings.oidc_jwt_algorithms)
    registry.max_signature_length = mldsa.MAX_SIGNATURE_SEGMENT_LENGTH
    return registry


def _has_kid(jwks: KeySet, kid: object) -> bool:
    return any(key.kid == kid for key in jwks.keys)


class OIDCClient:
    """
    외부 OIDC Provider와 통신하는 클라이언트

    - OIDC discovery를 통해 issuer 메타데이터 로딩
    - JWKS 캐싱 (TTL 기반), 토큰의 kid가 캐시에 없으면 다시 받기
    - JWT Access Token 검증

    Note: 이 서버는 OIDC Resource Server (Relying Party)입니다.
    외부 OIDC Provider(Keycloak, Auth0 등)에서 발급한 토큰을 검증합니다.
    """

    def __init__(self):
        self._metadata_cache: TTLCache = TTLCache(
            maxsize=1,
            ttl=settings.OIDC_JWKS_CACHE_TTL_SECONDS
        )
        self._jwks_cache: TTLCache = TTLCache(
            maxsize=1,
            ttl=settings.OIDC_JWKS_CACHE_TTL_SECONDS
        )
        self._jwks_refetched_at: float | None = None
        self._jwks_refetch_lock = asyncio.Lock()

    @property
    def discovery_url(self) -> str:
        """OIDC discovery endpoint URL"""
        if settings.OIDC_DISCOVERY_URL:
            return settings.OIDC_DISCOVERY_URL
        return f"{settings.OIDC_ISSUER_URL.rstrip('/')}/.well-known/openid-configuration"

    async def get_metadata(self) -> dict[str, Any]:
        """
        OIDC Provider 메타데이터 조회 (캐싱됨)

        Returns:
            OpenID Provider Configuration (issuer, jwks_uri, etc.)
        """
        cache_key = "metadata"
        if cache_key in self._metadata_cache:
            return self._metadata_cache[cache_key]

        async with httpx.AsyncClient() as client:
            response = await client.get(self.discovery_url)
            response.raise_for_status()
            metadata = response.json()

        self._metadata_cache[cache_key] = metadata
        logger.info(f"OIDC metadata loaded from {self.discovery_url}")
        return metadata

    async def get_jwks(self) -> KeySet:
        """
        JWKS (JSON Web Key Set) 조회 (캐싱됨). discovery의 jwks_uri에서 받는다.

        Returns:
            joserfc KeySet 객체
        """
        cache_key = "jwks"
        if cache_key in self._jwks_cache:
            return self._jwks_cache[cache_key]

        jwks = await self._fetch_jwks()
        self._jwks_cache[cache_key] = jwks
        return jwks

    async def _fetch_jwks(self) -> KeySet:
        """discovery의 jwks_uri에서 JWKS를 받는다 (캐시를 거치지 않는다)"""
        metadata = await self.get_metadata()
        jwks_uri = metadata.get("jwks_uri")
        if not jwks_uri:
            raise ValueError("OIDC metadata does not contain jwks_uri")

        async with httpx.AsyncClient() as client:
            response = await client.get(jwks_uri)
            response.raise_for_status()
            jwks_data = response.json()

        jwks = KeySet.import_key_set(jwks_data)
        logger.info(f"JWKS loaded from {jwks_uri}")
        return jwks

    async def _get_jwks_for(self, token: str) -> KeySet:
        """토큰 헤더의 kid가 캐시한 키 묶음에 없으면 JWKS를 한 번 다시 받는다 (키 교체 반영).

        동시에 온 요청은 한 번의 다시 받기를 함께 쓰고, 캐시는 받기에 성공했을 때만 바꾼다.
        대기 시간(JWKS_REFETCH_COOLDOWN_SECONDS)은 성공한 다시 받기부터 센다.
        """
        jwks = await self.get_jwks()
        kid = jws.extract_compact(token.encode(), registry=_jws_registry()).headers().get("kid")
        if kid is None or _has_kid(jwks, kid):
            return jwks

        async with self._jwks_refetch_lock:
            jwks = await self.get_jwks()
            if _has_kid(jwks, kid):
                return jwks
            if (
                self._jwks_refetched_at is not None
                and time.monotonic() - self._jwks_refetched_at < JWKS_REFETCH_COOLDOWN_SECONDS
            ):
                return jwks

            fresh = await self._fetch_jwks()
            self._jwks_cache["jwks"] = fresh
            self._jwks_refetched_at = time.monotonic()
            return fresh

    async def verify_token(self, token: str, audience: str | None = None) -> dict[str, Any]:
        """
        JWT Access Token 검증

        Args:
            token: Bearer 토큰 문자열
            audience: aud에 있어야 하는 값. None이면 OIDC_AUDIENCE이고 aud에 MCP_RESOURCE가 있으면 거절한다.
                빈 문자열이면 aud를 보지 않는다

        Returns:
            검증된 JWT 클레임

        Raises:
            HTTPException: 토큰 검증 실패 시
        """
        try:
            jwks = await self._get_jwks_for(token)

            # JWT 디코딩 및 서명 검증 (OIDC_JWT_ALGORITHMS의 비대칭 알고리즘만)
            decoded = jwt.decode(token, jwks, registry=_jws_registry())
            claims = decoded.claims

            # 표준 클레임(exp/nbf/iat) 검증
            _claims_registry.validate(claims)

            # issuer 검증
            if claims.get("iss") != settings.OIDC_ISSUER_URL:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=f"Invalid issuer: {claims.get('iss')}",
                )

            # audience 검증. MCP 토큰(aud에 MCP_RESOURCE)은 OIDC_AUDIENCE를 함께 담아도 기본 audience로는 받지 않는다
            expected_audience = settings.OIDC_AUDIENCE if audience is None else audience
            audiences = token_audiences(claims)
            if (
                    (expected_audience and expected_audience not in audiences)
                    or (audience is None and settings.MCP_RESOURCE and settings.MCP_RESOURCE in audiences)
            ):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid audience",
                )

            return dict(claims)

        except JoseError as e:
            logger.warning(f"JWT verification failed: {e}")
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"Invalid token: {str(e)}",
            )
        except httpx.HTTPError:
            logger.exception("Failed to fetch JWKS")
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service unavailable",
            )


# 싱글톤 OIDC 클라이언트 인스턴스
oidc_client = OIDCClient()
