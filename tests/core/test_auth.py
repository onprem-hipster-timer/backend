"""
OIDC 인증 모듈 테스트

OIDCClient, CurrentUser, get_current_user dependency 테스트
"""
import asyncio
import json
import time
from base64 import urlsafe_b64encode
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from joserfc import jwt
from joserfc.jwk import ECKey, KeySet, RSAKey

from app.core.auth.audience import ANY_AUDIENCE, AudiencePolicy

# OIDC_JWT_ALGORITHMS 기본값
DEFAULT_JWT_ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"]


# ============================================================================
# 테스트용 RSA 키 동적 생성
# ============================================================================

def generate_rsa_keypair():
    """테스트용 RSA 키 쌍 동적 생성"""
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
    )

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )

    public_key = private_key.public_key()
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    # JWKS 형태로 공개키 변환
    jwk = RSAKey.import_key(public_pem, parameters={"use": "sig", "kid": "test-key-id"})
    jwks = {"keys": [jwk.as_dict()]}

    return private_pem, public_pem, jwks


# 테스트 시작 시 한 번만 생성
TEST_PRIVATE_KEY, TEST_PUBLIC_KEY, TEST_JWKS = generate_rsa_keypair()


def create_test_token(
        sub: str = "test-user-123",
        email: str = "test@example.com",
        name: str = "Test User",
        iss: str = "https://test-issuer.example.com",
        aud: str | list = "test-client-id",
        exp_delta: timedelta = timedelta(hours=1),
        extra_claims: dict = None,
) -> str:
    """테스트용 JWT 토큰 생성"""
    now = int(time.time())
    exp = now + int(exp_delta.total_seconds())

    claims = {
        "sub": sub,
        "email": email,
        "name": name,
        "iss": iss,
        "aud": aud,
        "iat": now,
        "exp": exp,
    }

    if extra_claims:
        claims.update(extra_claims)

    header = {"alg": "RS256", "kid": "test-key-id"}
    private_key = RSAKey.import_key(TEST_PRIVATE_KEY)
    token = jwt.encode(header, claims, private_key, algorithms=["RS256"])
    return token


# ============================================================================
# CurrentUser 모델 테스트
# ============================================================================

class TestCurrentUser:
    """CurrentUser 모델 테스트"""

    def test_create_current_user_minimal(self):
        """최소 필수 필드로 CurrentUser 생성"""
        from app.core.auth import CurrentUser

        user = CurrentUser(sub="user-123")

        assert user.sub == "user-123"
        assert user.email is None
        assert user.name is None
        assert user.raw_claims == {}

    def test_create_current_user_full(self):
        """모든 필드로 CurrentUser 생성"""
        from app.core.auth import CurrentUser

        user = CurrentUser(
            sub="user-123",
            email="test@example.com",
            name="Test User",
            raw_claims={"custom": "claim"},
        )

        assert user.sub == "user-123"
        assert user.email == "test@example.com"
        assert user.name == "Test User"
        assert user.raw_claims == {"custom": "claim"}


# ============================================================================
# OIDCClient 테스트
# ============================================================================

class TestOIDCClient:
    """OIDCClient 클래스 테스트"""

    def test_discovery_url_default(self):
        """OIDC discovery URL 기본 생성"""
        from app.core.auth import OIDCClient

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            assert client.discovery_url == "https://issuer.example.com/.well-known/openid-configuration"

    def test_discovery_url_custom(self):
        """커스텀 discovery URL 사용"""
        from app.core.auth import OIDCClient

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = "https://custom.example.com/oidc/.well-known/openid-configuration"
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            assert client.discovery_url == "https://custom.example.com/oidc/.well-known/openid-configuration"

    def test_discovery_url_trailing_slash(self):
        """issuer URL 끝에 슬래시가 있어도 올바르게 처리"""
        from app.core.auth import OIDCClient

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com/"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            assert client.discovery_url == "https://issuer.example.com/.well-known/openid-configuration"

    @pytest.mark.asyncio
    async def test_get_metadata_success(self):
        """OIDC metadata 조회 성공"""
        from app.core.auth import OIDCClient

        mock_metadata = {
            "issuer": "https://issuer.example.com",
            "jwks_uri": "https://issuer.example.com/.well-known/jwks.json",
            "authorization_endpoint": "https://issuer.example.com/authorize",
            "token_endpoint": "https://issuer.example.com/token",
        }

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            with patch("httpx.AsyncClient") as mock_client_class:
                mock_response = MagicMock()
                mock_response.json.return_value = mock_metadata
                mock_response.raise_for_status = MagicMock()

                mock_client = AsyncMock()
                mock_client.get = AsyncMock(return_value=mock_response)
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=None)
                mock_client_class.return_value = mock_client

                metadata = await client.get_metadata()

                assert metadata == mock_metadata
                assert metadata["issuer"] == "https://issuer.example.com"

    @pytest.mark.asyncio
    async def test_get_metadata_cached(self):
        """OIDC metadata 캐싱 확인"""
        from app.core.auth import OIDCClient

        mock_metadata = {
            "issuer": "https://issuer.example.com",
            "jwks_uri": "https://issuer.example.com/.well-known/jwks.json",
        }

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            with patch("httpx.AsyncClient") as mock_client_class:
                mock_response = MagicMock()
                mock_response.json.return_value = mock_metadata
                mock_response.raise_for_status = MagicMock()

                mock_client = AsyncMock()
                mock_client.get = AsyncMock(return_value=mock_response)
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=None)
                mock_client_class.return_value = mock_client

                # 첫 번째 호출 - HTTP 요청
                metadata1 = await client.get_metadata()
                # 두 번째 호출 - 캐시에서
                metadata2 = await client.get_metadata()

                # HTTP 요청은 한 번만 발생해야 함
                assert mock_client.get.call_count == 1
                assert metadata1 == metadata2

    @pytest.mark.asyncio
    async def test_get_jwks_success(self):
        """JWKS 조회 성공"""
        from app.core.auth import OIDCClient

        mock_metadata = {
            "issuer": "https://issuer.example.com",
            "jwks_uri": "https://issuer.example.com/.well-known/jwks.json",
        }

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            with patch("httpx.AsyncClient") as mock_client_class:
                # 첫 번째 호출: metadata, 두 번째 호출: JWKS
                mock_metadata_response = MagicMock()
                mock_metadata_response.json.return_value = mock_metadata
                mock_metadata_response.raise_for_status = MagicMock()

                mock_jwks_response = MagicMock()
                mock_jwks_response.json.return_value = TEST_JWKS
                mock_jwks_response.raise_for_status = MagicMock()

                mock_client = AsyncMock()
                mock_client.get = AsyncMock(side_effect=[mock_metadata_response, mock_jwks_response])
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=None)
                mock_client_class.return_value = mock_client

                jwks = await client.get_jwks()

                # JsonWebKey 객체가 반환되어야 함
                assert jwks is not None

    @pytest.mark.asyncio
    async def test_get_jwks_no_jwks_uri(self):
        """metadata에 jwks_uri가 없는 경우"""
        from app.core.auth import OIDCClient

        mock_metadata = {
            "issuer": "https://issuer.example.com",
            # jwks_uri 누락
        }

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            with patch("httpx.AsyncClient") as mock_client_class:
                mock_response = MagicMock()
                mock_response.json.return_value = mock_metadata
                mock_response.raise_for_status = MagicMock()

                mock_client = AsyncMock()
                mock_client.get = AsyncMock(return_value=mock_response)
                mock_client.__aenter__ = AsyncMock(return_value=mock_client)
                mock_client.__aexit__ = AsyncMock(return_value=None)
                mock_client_class.return_value = mock_client

                with pytest.raises(ValueError, match="jwks_uri"):
                    await client.get_jwks()

    @pytest.mark.asyncio
    async def test_verify_token_valid(self):
        """유효한 토큰 검증 성공"""
        from app.core.auth import OIDCClient

        # 유효한 토큰 생성
        token = create_test_token(
            iss="https://issuer.example.com",
            aud="test-client-id",
        )

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            mock_settings.OIDC_AUDIENCE = "test-client-id"

            client = OIDCClient()

            # get_jwks를 mock하여 테스트용 JWKS 반환
            jwks = KeySet.import_key_set(TEST_JWKS)
            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = jwks

                claims = await client.verify_token(token)

                assert claims["sub"] == "test-user-123"
                assert claims["email"] == "test@example.com"
                assert claims["iss"] == "https://issuer.example.com"

    @pytest.mark.asyncio
    async def test_verify_token_invalid_issuer(self):
        """잘못된 issuer의 토큰 검증 실패"""
        from app.core.auth import OIDCClient

        # 잘못된 issuer로 토큰 생성
        token = create_test_token(
            iss="https://wrong-issuer.example.com",
            aud="test-client-id",
        )

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            mock_settings.OIDC_AUDIENCE = "test-client-id"

            client = OIDCClient()

            jwks = KeySet.import_key_set(TEST_JWKS)
            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = jwks

                with pytest.raises(HTTPException) as exc_info:
                    await client.verify_token(token)

                assert exc_info.value.status_code == 401
                assert "issuer" in exc_info.value.detail.lower()

    @pytest.mark.asyncio
    async def test_verify_token_invalid_audience(self):
        """잘못된 audience의 토큰 검증 실패"""
        from app.core.auth import OIDCClient

        # 잘못된 audience로 토큰 생성
        token = create_test_token(
            iss="https://issuer.example.com",
            aud="wrong-client-id",
        )

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            mock_settings.OIDC_AUDIENCE = "correct-client-id"

            client = OIDCClient()

            jwks = KeySet.import_key_set(TEST_JWKS)
            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = jwks

                with pytest.raises(HTTPException) as exc_info:
                    await client.verify_token(token)

                assert exc_info.value.status_code == 401
                assert "audience" in exc_info.value.detail.lower()

    @pytest.mark.asyncio
    async def test_verify_token_expired(self):
        """만료된 토큰 검증 실패"""
        from app.core.auth import OIDCClient

        # 만료된 토큰 생성
        token = create_test_token(
            iss="https://issuer.example.com",
            aud="test-client-id",
            exp_delta=timedelta(hours=-1),  # 1시간 전에 만료
        )

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            mock_settings.OIDC_AUDIENCE = "test-client-id"

            client = OIDCClient()

            jwks = KeySet.import_key_set(TEST_JWKS)
            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = jwks

                with pytest.raises(HTTPException) as exc_info:
                    await client.verify_token(token)

                assert exc_info.value.status_code == 401

    @pytest.mark.parametrize(
        "aud, policy, accepted",
        [
            ("hook-audience", AudiencePolicy(required="hook-audience"), True),
            (["other", "hook-audience"], AudiencePolicy(required="hook-audience"), True),
            ("test-client-id", AudiencePolicy(required="hook-audience"), False),
            ("anything", ANY_AUDIENCE, True),
            (["test-client-id", "blocked"], AudiencePolicy(rejected=frozenset({"blocked"})), False),
        ],
        ids=["문자열_aud가_요구한_값", "목록_aud에_요구한_값", "요구한_값이_aud에_없음", "규칙이_비면_aud를_보지_않음",
             "거절한_값이_aud에_있음"],
    )
    @pytest.mark.asyncio
    async def test_넘긴_규칙으로_aud를_확인한다(self, aud, policy, accepted):
        """규칙을 넘기면 앱 토큰의 규칙 대신 그 규칙으로 aud를 본다"""
        from app.core.auth import OIDCClient

        token = create_test_token(iss="https://issuer.example.com", aud=aud)

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            mock_settings.OIDC_AUDIENCE = "test-client-id"

            client = OIDCClient()

            jwks = KeySet.import_key_set(TEST_JWKS)
            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = jwks

                if accepted:
                    assert (await client.verify_token(token, policy))["sub"] == "test-user-123"
                else:
                    with pytest.raises(HTTPException) as exc_info:
                        await client.verify_token(token, policy)
                    assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_OIDC_JWT_ALGORITHMS에_없는_알고리즘의_토큰은_401이다(self):
        from app.core.auth import OIDCClient

        token = create_test_token(iss="https://issuer.example.com")

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = ["ES256"]
            mock_settings.OIDC_AUDIENCE = "test-client-id"

            client = OIDCClient()

            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.return_value = KeySet.import_key_set(TEST_JWKS)

                with pytest.raises(HTTPException) as exc_info:
                    await client.verify_token(token)

                assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_verify_token_http_error(self):
        """JWKS 조회 실패 시 503 반환"""
        from app.core.auth import OIDCClient

        with patch("app.core.auth.client.settings") as mock_settings:
            mock_settings.OIDC_ISSUER_URL = "https://issuer.example.com"
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600

            client = OIDCClient()

            with patch.object(client, "get_jwks", new_callable=AsyncMock) as mock_get_jwks:
                mock_get_jwks.side_effect = httpx.HTTPError("Connection failed")

                with pytest.raises(HTTPException) as exc_info:
                    await client.verify_token("some-token")

                assert exc_info.value.status_code == 503
                assert "unavailable" in exc_info.value.detail.lower()


# ============================================================================
# 모르는 kid의 JWKS 다시 받기
# ============================================================================

REFETCH_ISSUER = "https://issuer.example.com"
REFETCH_DISCOVERY = f"{REFETCH_ISSUER}/.well-known/openid-configuration"
REFETCH_JWKS_URI = f"{REFETCH_ISSUER}/.well-known/jwks.json"


def _ec_key(kid: str) -> ECKey:
    return ECKey.generate_key("P-256", parameters={"kid": kid, "use": "sig"}, private=True)


def _signed(key: ECKey, kid: str | None) -> str:
    now = int(time.time())
    claims = {"iss": REFETCH_ISSUER, "aud": "test-client-id", "sub": "rotated-user", "iat": now, "exp": now + 600}
    header = {"alg": "ES256"}
    if kid is not None:
        header["kid"] = kid
    return jwt.encode(header, claims, key, algorithms=["ES256"])


class FakeIssuer:
    """discovery와 jwks_uri에 답하는 발급자. keys를 바꾸면 다음 JWKS 응답이 바뀐다"""

    def __init__(self, *keys: ECKey):
        self.keys = list(keys)
        self.jwks_fetches = 0
        self.metadata_fetches = 0
        self.fail_jwks = False
        self.jwks_delay = 0.0

    async def get(self, url):
        response = MagicMock()
        response.raise_for_status = MagicMock()
        if url == REFETCH_DISCOVERY:
            self.metadata_fetches += 1
            response.json.return_value = {"issuer": REFETCH_ISSUER, "jwks_uri": REFETCH_JWKS_URI}
            return response
        assert url == REFETCH_JWKS_URI
        self.jwks_fetches += 1
        await asyncio.sleep(self.jwks_delay)
        if self.fail_jwks:
            raise httpx.ConnectError("unreachable")
        response.json.return_value = {"keys": [k.as_dict(private=False) for k in self.keys]}
        return response


@pytest.fixture
def issuer():
    fake = FakeIssuer(_ec_key("old"))
    with patch("app.core.auth.client.settings") as mock_settings, \
            patch("httpx.AsyncClient") as mock_client_class:
        mock_settings.OIDC_ISSUER_URL = REFETCH_ISSUER
        mock_settings.OIDC_DISCOVERY_URL = None
        mock_settings.OIDC_AUDIENCE = "test-client-id"
        mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
        mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=fake.get)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_client
        yield fake


class TestJwksRefetchOnUnknownKid:
    """토큰의 kid가 캐시한 키 묶음에 없으면 JWKS를 한 번 다시 받아 검증한다"""

    @pytest.mark.asyncio
    async def test_키가_바뀐_뒤_새_kid_토큰은_다시_받은_키로_통과한다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        old = issuer.keys[0]
        assert (await client.verify_token(_signed(old, "old")))["sub"] == "rotated-user"

        new = _ec_key("new")
        issuer.keys = [old, new]
        claims = await client.verify_token(_signed(new, "new"))

        assert claims["sub"] == "rotated-user"
        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    async def test_다시_받은_뒤에는_새_키를_캐시에서_쓴다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        await client.verify_token(_signed(issuer.keys[0], "old"))
        new = _ec_key("new")
        issuer.keys = [new]
        await client.verify_token(_signed(new, "new"))
        await client.verify_token(_signed(new, "new"))

        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    async def test_다시_받은_키에도_kid가_없으면_401이다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(_signed(_ec_key("unknown"), "unknown"))

        assert exc_info.value.status_code == 401
        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    async def test_대기_시간_안의_모르는_kid는_다시_받지_않고_401이다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        stranger = _ec_key("unknown")
        with pytest.raises(HTTPException):
            await client.verify_token(_signed(stranger, "unknown"))
        assert issuer.jwks_fetches == 2

        new = _ec_key("new")
        issuer.keys.append(new)
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(_signed(new, "new"))

        assert exc_info.value.status_code == 401
        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    async def test_대기_시간이_지나면_모르는_kid로_다시_받는다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        with patch("app.core.auth.client.JWKS_REFETCH_COOLDOWN_SECONDS", 0):
            with pytest.raises(HTTPException):
                await client.verify_token(_signed(_ec_key("unknown"), "unknown"))
            new = _ec_key("new")
            issuer.keys.append(new)
            claims = await client.verify_token(_signed(new, "new"))

        assert claims["sub"] == "rotated-user"
        assert issuer.jwks_fetches == 3

    @pytest.mark.asyncio
    async def test_kid_없는_토큰은_다시_받지_않는다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        assert (await client.verify_token(_signed(issuer.keys[0], None)))["sub"] == "rotated-user"
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(_signed(_ec_key("other"), None))

        assert exc_info.value.status_code == 401
        assert issuer.jwks_fetches == 1

    @pytest.mark.asyncio
    async def test_형식이_깨진_토큰은_다시_받지_않고_401이다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token("not-a-jwt")

        assert exc_info.value.status_code == 401
        assert issuer.jwks_fetches <= 1

    @pytest.mark.asyncio
    async def test_다시_받기가_실패하면_503이다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        await client.verify_token(_signed(issuer.keys[0], "old"))
        issuer.fail_jwks = True
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(_signed(_ec_key("new"), "new"))

        assert exc_info.value.status_code == 503
        assert "unavailable" in exc_info.value.detail.lower()

    @pytest.mark.asyncio
    async def test_다시_받기가_실패해도_알던_kid_토큰은_캐시한_키로_통과한다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        old = issuer.keys[0]
        await client.verify_token(_signed(old, "old"))
        issuer.fail_jwks = True
        with pytest.raises(HTTPException):
            await client.verify_token(_signed(_ec_key("new"), "new"))

        assert (await client.verify_token(_signed(old, "old")))["sub"] == "rotated-user"

    @pytest.mark.asyncio
    async def test_다시_받기가_실패한_뒤_발급자가_돌아오면_새_kid_토큰이_통과한다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        await client.verify_token(_signed(issuer.keys[0], "old"))
        new = _ec_key("new")
        issuer.fail_jwks = True
        with pytest.raises(HTTPException):
            await client.verify_token(_signed(new, "new"))

        issuer.fail_jwks = False
        issuer.keys.append(new)

        assert (await client.verify_token(_signed(new, "new")))["sub"] == "rotated-user"

    @pytest.mark.asyncio
    async def test_새_kid_토큰이_동시에_와도_모두_통과하고_한_번만_다시_받는다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        await client.verify_token(_signed(issuer.keys[0], "old"))
        new = _ec_key("new")
        issuer.keys.append(new)
        issuer.jwks_delay = 0.01

        results = await asyncio.gather(*(client.verify_token(_signed(new, "new")) for _ in range(5)))

        assert [claims["sub"] for claims in results] == ["rotated-user"] * 5
        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    @pytest.mark.parametrize("kid", [123, ["old"], {"a": 1}, None, ""])
    async def test_kid가_문자열이_아니거나_빈_토큰은_401이다(self, issuer, kid):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        _, payload, signature = _signed(issuer.keys[0], "old").split(".")
        header = urlsafe_b64encode(json.dumps({"alg": "ES256", "kid": kid}).encode()).rstrip(b"=").decode()
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(f"{header}.{payload}.{signature}")

        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_알던_kid는_TTL_동안_다시_받지_않는다(self, issuer):
        from app.core.auth import OIDCClient

        client = OIDCClient()
        for _ in range(3):
            await client.verify_token(_signed(issuer.keys[0], "old"))

        assert issuer.jwks_fetches == 1
        assert issuer.metadata_fetches == 1


# ============================================================================
# ES256 JWT 검증: Kratos 세션 토크나이저 모양의 토큰
# ============================================================================

KRATOS_ISSUER = "https://api.momeet.date/auth/"
KRATOS_AUDIENCE = "https://api.momeet.date"
KRATOS_KEY = ECKey.generate_key("P-256", parameters={"kid": "kratos-test", "use": "sig"}, private=True)
KRATOS_PUBLIC_JWKS = {"keys": [KRATOS_KEY.as_dict(private=False)]}


def create_kratos_token(
        key: ECKey = KRATOS_KEY,
        iss: str = KRATOS_ISSUER,
        name: str | None = "Kratos User",
) -> str:
    """Kratos tokenizer(api 템플릿)가 내는 모양의 JWT.

    Kratos가 iss, sub, sid, iat, nbf, exp, jti를 넣고, claims mapper가
    aud, email, email_verified, name(trait이 있을 때만)을 넣는다.
    """
    now = int(time.time())
    claims = {
        "iss": iss,
        "sub": "9f1c3a52-6a0e-4c2b-9d3f-1b2c3d4e5f60",
        "sid": "5d0f8c1e-2b3a-4c5d-8e9f-0a1b2c3d4e5f",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "jti": "0c9b8a7d-6e5f-4a3b-2c1d-0e9f8a7b6c5d",
        "aud": KRATOS_AUDIENCE,
        "email": "kratos@example.com",
        "email_verified": True,
    }
    if name is not None:
        claims["name"] = name
    return jwt.encode({"alg": "ES256", "kid": "kratos-test"}, claims, key, algorithms=["ES256"])


class TestEs256Token:
    """발급자의 JWKS에 있는 ES256 공개 키로 검증"""

    @pytest.fixture
    def kratos_jwks(self):
        """발급자의 jwks_uri가 돌려주는 JWKS. 테스트가 바꿔 끼울 수 있다"""
        return {"jwks": KRATOS_PUBLIC_JWKS}

    @pytest.fixture
    def kratos_settings(self, kratos_jwks):
        from app.core.auth import OIDCClient

        async def get_jwks(self):
            return KeySet.import_key_set(kratos_jwks["jwks"])

        with patch("app.core.auth.client.settings") as mock_settings, \
                patch.object(OIDCClient, "get_jwks", get_jwks):
            mock_settings.OIDC_ISSUER_URL = KRATOS_ISSUER
            mock_settings.OIDC_AUDIENCE = KRATOS_AUDIENCE
            mock_settings.OIDC_DISCOVERY_URL = None
            mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
            mock_settings.oidc_jwt_algorithms = DEFAULT_JWT_ALGORITHMS
            yield mock_settings

    @pytest.mark.asyncio
    async def test_kratos_token_verified(self, kratos_settings):
        """Kratos 모양의 ES256 토큰이 검증되고 CurrentUser로 매핑된다"""
        from app.core.auth import CurrentUser, OIDCClient

        client = OIDCClient()
        claims = await client.verify_token(create_kratos_token())

        user = CurrentUser.from_claims(claims)
        assert user.sub == "9f1c3a52-6a0e-4c2b-9d3f-1b2c3d4e5f60"
        assert user.email == "kratos@example.com"
        assert user.email_verified is True
        assert user.name == "Kratos User"
        assert user.picture is None

    @pytest.mark.asyncio
    async def test_kratos_token_without_name(self, kratos_settings):
        """name trait이 없는 계정의 토큰도 통과한다 (name은 선택 클레임)"""
        from app.core.auth import CurrentUser, OIDCClient

        claims = await OIDCClient().verify_token(create_kratos_token(name=None))

        assert CurrentUser.from_claims(claims).name is None

    @pytest.mark.asyncio
    async def test_issuer_without_trailing_slash_rejected(self, kratos_settings):
        """iss는 Kratos public base_url과 끝 슬래시까지 정확히 같아야 한다"""
        from app.core.auth import OIDCClient

        client = OIDCClient()
        token = create_kratos_token(iss=KRATOS_ISSUER.rstrip("/"))
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(token)

        assert exc_info.value.status_code == 401
        assert "issuer" in exc_info.value.detail.lower()

    @pytest.mark.asyncio
    async def test_token_signed_by_other_key_rejected(self, kratos_settings):
        """kid가 같아도 JWKS에 없는 키로 서명한 토큰은 거부"""
        from app.core.auth import OIDCClient

        other_key = ECKey.generate_key("P-256", parameters={"kid": "kratos-test", "use": "sig"}, private=True)
        client = OIDCClient()
        token = create_kratos_token(key=other_key)
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(token)

        assert exc_info.value.status_code == 401

    @pytest.mark.asyncio
    async def test_empty_jwks_rejects_tokens(self, kratos_settings, kratos_jwks):
        """JWKS에 키가 없으면 모든 토큰이 401"""
        from app.core.auth import OIDCClient

        kratos_jwks["jwks"] = {"keys": []}
        client = OIDCClient()
        token = create_kratos_token()
        with pytest.raises(HTTPException) as exc_info:
            await client.verify_token(token)

        assert exc_info.value.status_code == 401


# ============================================================================
# get_current_user 테스트
# ============================================================================

class TestGetCurrentUser:
    """get_current_user dependency 테스트"""

    @pytest.mark.asyncio
    async def test_oidc_disabled_returns_mock_user(self):
        """OIDC 비활성화 시 mock 사용자 반환"""
        from app.core.auth import get_current_user

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = False

            user = await get_current_user(request=mock_request, credentials=None)

            assert user.sub == "test-user-id"
            assert user.email == "test@example.com"
            assert user.name == "Test User"

    @pytest.mark.asyncio
    async def test_oidc_enabled_no_credentials(self):
        """OIDC 활성화 상태에서 credentials 없으면 401"""
        from app.core.auth import get_current_user

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            with pytest.raises(HTTPException) as exc_info:
                await get_current_user(request=mock_request, credentials=None)

            assert exc_info.value.status_code == 401
            assert "Authorization" in exc_info.value.detail

    @pytest.mark.asyncio
    async def test_oidc_enabled_missing_sub_claim(self):
        """sub 클레임이 없는 토큰"""
        from app.core.auth import get_current_user, oidc_client

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials="some-token",
            )

            # verify_token이 sub 없는 클레임 반환하도록 mock
            with patch.object(oidc_client, "verify_token", new_callable=AsyncMock) as mock_verify:
                mock_verify.return_value = {
                    "iss": "https://issuer.example.com",
                    "aud": "test-client-id",
                    # sub 누락
                }

                with pytest.raises(HTTPException) as exc_info:
                    await get_current_user(request=mock_request, credentials=credentials)

                assert exc_info.value.status_code == 401
                assert "sub" in exc_info.value.detail.lower()

    @pytest.mark.asyncio
    async def test_oidc_enabled_valid_token(self):
        """유효한 토큰으로 CurrentUser 반환"""
        from app.core.auth import get_current_user, oidc_client

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials="valid-token",
            )

            claims = {
                "sub": "user-123",
                "email": "user@example.com",
                "name": "Valid User",
                "iss": "https://issuer.example.com",
                "aud": "test-client-id",
                "schema_id": "default",
            }

            with patch.object(oidc_client, "verify_token", new_callable=AsyncMock) as mock_verify:
                mock_verify.return_value = claims

                user = await get_current_user(request=mock_request, credentials=credentials)

                assert user.sub == "user-123"
                assert user.email == "user@example.com"
                assert user.name == "Valid User"
                assert user.raw_claims == claims


# ============================================================================
# get_optional_current_user 테스트
# ============================================================================

class TestGetOptionalCurrentUser:
    """get_optional_current_user dependency 테스트"""

    @pytest.mark.asyncio
    async def test_oidc_disabled_returns_mock_user(self):
        """OIDC 비활성화 시 mock 사용자 반환"""
        from app.core.auth import get_optional_current_user

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = False

            user = await get_optional_current_user(request=mock_request, credentials=None)

            assert user is not None
            assert user.sub == "test-user-id"

    @pytest.mark.asyncio
    async def test_oidc_enabled_no_credentials_returns_none(self):
        """OIDC 활성화 상태에서 credentials 없으면 None 반환 (401 아님)"""
        from app.core.auth import get_optional_current_user

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            user = await get_optional_current_user(request=mock_request, credentials=None)

            assert user is None

    @pytest.mark.asyncio
    async def test_oidc_enabled_invalid_token_returns_none(self):
        """OIDC 활성화 상태에서 잘못된 토큰이면 None 반환 (401 아님)"""
        from app.core.auth import get_optional_current_user, oidc_client

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials="invalid-token",
            )

            with patch.object(oidc_client, "verify_token", new_callable=AsyncMock) as mock_verify:
                mock_verify.side_effect = HTTPException(status_code=401, detail="Invalid token")

                user = await get_optional_current_user(request=mock_request, credentials=credentials)

                assert user is None

    @pytest.mark.asyncio
    async def test_oidc_enabled_valid_token_returns_user(self):
        """OIDC 활성화 상태에서 유효한 토큰이면 CurrentUser 반환"""
        from app.core.auth import get_optional_current_user, oidc_client

        mock_request = MagicMock()
        mock_request.state.current_user = None

        with patch("app.core.auth.dependencies.settings") as mock_settings:
            mock_settings.OIDC_ENABLED = True

            credentials = HTTPAuthorizationCredentials(
                scheme="Bearer",
                credentials="valid-token",
            )

            claims = {
                "sub": "user-456",
                "email": "optional@example.com",
                "name": "Optional User",
                "iss": "https://issuer.example.com",
                "aud": "test-client-id",
                "schema_id": "default",
            }

            with patch.object(oidc_client, "verify_token", new_callable=AsyncMock) as mock_verify:
                mock_verify.return_value = claims

                user = await get_optional_current_user(request=mock_request, credentials=credentials)

                assert user is not None
                assert user.sub == "user-456"


# ============================================================================
# AuthenticationRequiredError 테스트
# ============================================================================

class TestAuthenticationRequiredError:
    """AuthenticationRequiredError 테스트"""

    def test_error_attributes(self):
        """에러 속성 확인"""
        from app.core.error_handlers import AuthenticationRequiredError

        error = AuthenticationRequiredError()

        assert error.status_code == 401
        assert "인증" in error.detail
        assert "Bearer" in error.detail

    def test_custom_detail(self):
        """커스텀 메시지로 에러 생성"""
        from app.core.error_handlers import AuthenticationRequiredError

        error = AuthenticationRequiredError(detail="Custom auth error")

        assert error.detail == "Custom auth error"
        assert error.status_code == 401
