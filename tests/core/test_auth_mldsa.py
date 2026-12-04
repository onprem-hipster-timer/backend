"""
ML-DSA 토큰 검증 (RFC 9964)

발급자의 JWKS에 kty "AKP" 키가 있으면 OIDC_JWT_ALGORITHMS에 넣은 ML-DSA-44·65·87 토큰을 검증한다.
키 찾기(kid)·모르는 kid의 다시 받기·클레임 확인·오류 응답은 RS256·ES256 토큰과 같다.
"""
import json
import time
from base64 import urlsafe_b64decode, urlsafe_b64encode
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from cryptography.hazmat.primitives.asymmetric import mldsa, rsa
from fastapi import HTTPException
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey

ISSUER = "https://issuer.example.com"
AUDIENCE = "test-client-id"
DISCOVERY = f"{ISSUER}/.well-known/openid-configuration"
JWKS_URI = f"{ISSUER}/.well-known/jwks.json"
ALL_ALGORITHMS = ["RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "ML-DSA-44", "ML-DSA-65", "ML-DSA-87"]

PRIVATE_KEY_TYPES = {
    "ML-DSA-44": mldsa.MLDSA44PrivateKey,
    "ML-DSA-65": mldsa.MLDSA65PrivateKey,
    "ML-DSA-87": mldsa.MLDSA87PrivateKey,
}
# alg별 키 하나씩 (생성 비용을 줄이려고 모듈에서 한 번 만든다)
KEYS = {alg: key_type.generate() for alg, key_type in PRIVATE_KEY_TYPES.items()}
RSA_KEY = RSAKey.import_key(rsa.generate_private_key(public_exponent=65537, key_size=2048))


def _b64(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode()


def _claims(**overrides) -> dict:
    now = int(time.time())
    return {"iss": ISSUER, "aud": AUDIENCE, "sub": "pq-user", "iat": now, "exp": now + 600, **overrides}


def akp_jwk(alg: str, kid: str, key=None) -> dict:
    """발급자가 내는 모양의 AKP 공개 키"""
    key = key or KEYS[alg]
    return {"kty": "AKP", "alg": alg, "kid": kid, "use": "sig", "pub": _b64(key.public_key().public_bytes_raw())}


def rsa_jwk(kid: str) -> dict:
    return RSA_KEY.as_dict(private=False, kid=kid, use="sig")


def mldsa_token(alg: str, kid: str, key=None, claims: dict | None = None, header_alg: str | None = None) -> str:
    """header.payload의 ASCII 바이트에 빈 context로 서명한 compact JWS"""
    key = key or KEYS[alg]
    header = _b64(json.dumps({"alg": header_alg or alg, "kid": kid, "typ": "JWT"}).encode())
    payload = _b64(json.dumps(claims or _claims()).encode())
    signing_input = f"{header}.{payload}"
    return f"{signing_input}.{_b64(key.sign(signing_input.encode()))}"


def rs256_token(kid: str, claims: dict | None = None) -> str:
    return jwt.encode({"alg": "RS256", "kid": kid, "typ": "JWT"}, claims or _claims(), RSA_KEY, algorithms=["RS256"])


class FakeIssuer:
    """discovery와 jwks_uri에 답하는 발급자. keys(JWK dict 목록)를 바꾸면 다음 JWKS 응답이 바뀐다"""

    def __init__(self, keys: list[dict]):
        self.keys = keys
        self.jwks_fetches = 0

    async def get(self, url):
        response = MagicMock()
        response.raise_for_status = MagicMock()
        if url == DISCOVERY:
            response.json.return_value = {"issuer": ISSUER, "jwks_uri": JWKS_URI}
            return response
        assert url == JWKS_URI
        self.jwks_fetches += 1
        response.json.return_value = {"keys": list(self.keys)}
        return response


@pytest.fixture
def mock_settings():
    with patch("app.core.auth.client.settings") as mock_settings:
        mock_settings.OIDC_ISSUER_URL = ISSUER
        mock_settings.OIDC_DISCOVERY_URL = None
        mock_settings.OIDC_AUDIENCE = AUDIENCE
        mock_settings.OIDC_JWKS_CACHE_TTL_SECONDS = 3600
        mock_settings.oidc_jwt_algorithms = ALL_ALGORITHMS
        yield mock_settings


@pytest.fixture
def issuer(mock_settings):
    fake = FakeIssuer([akp_jwk("ML-DSA-44", "pq44"), akp_jwk("ML-DSA-65", "pq65"), akp_jwk("ML-DSA-87", "pq87")])
    with patch("httpx.AsyncClient") as mock_client_class:
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(side_effect=fake.get)
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_class.return_value = mock_client
        yield fake


async def verify(token: str) -> dict:
    from app.core.auth import OIDCClient

    return await OIDCClient().verify_token(token)


async def rejected(token: str) -> HTTPException:
    """검증이 401 Invalid token으로 끝나는지 확인하고 그 예외를 돌려준다"""
    with pytest.raises(HTTPException) as exc_info:
        await verify(token)
    assert exc_info.value.status_code == 401
    return exc_info.value


KID = {"ML-DSA-44": "pq44", "ML-DSA-65": "pq65", "ML-DSA-87": "pq87"}


class TestMlDsaSignature:
    """서명과 키"""

    @pytest.mark.asyncio
    @pytest.mark.parametrize("alg", ["ML-DSA-44", "ML-DSA-65", "ML-DSA-87"])
    async def test_JWKS의_AKP_키로_서명한_토큰은_통과한다(self, issuer, alg):
        assert (await verify(mldsa_token(alg, KID[alg])))["sub"] == "pq-user"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("alg", ["ML-DSA-65", "ML-DSA-87"])
    async def test_서명을_한_바이트_바꾼_토큰은_401이다(self, issuer, alg):
        header, payload, signature = mldsa_token(alg, KID[alg]).split(".")
        sig = bytearray(urlsafe_b64decode(signature + "=" * (-len(signature) % 4)))
        sig[100] ^= 0x01
        exc = await rejected(f"{header}.{payload}.{_b64(bytes(sig))}")
        assert exc.detail.startswith("Invalid token")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("alg", ["ML-DSA-65", "ML-DSA-44"])
    async def test_페이로드를_바꾼_토큰은_401이다(self, issuer, alg):
        header, _, signature = mldsa_token(alg, KID[alg]).split(".")
        payload = _b64(json.dumps(_claims(sub="someone-else")).encode())
        exc = await rejected(f"{header}.{payload}.{signature}")
        assert exc.detail.startswith("Invalid token")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("alg", ["ML-DSA-65", "ML-DSA-87"])
    async def test_kid가_같아도_JWKS에_없는_키로_서명한_토큰은_401이다(self, issuer, alg):
        other = PRIVATE_KEY_TYPES[alg].generate()
        exc = await rejected(mldsa_token(alg, KID[alg], key=other))
        assert exc.detail.startswith("Invalid token")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("header_alg", ["ML-DSA-44", "ML-DSA-87", "RS256"])
    async def test_헤더_alg가_키의_alg와_다르면_401이다(self, issuer, header_alg):
        """ML-DSA-65 키로 서명하고 헤더 alg만 다른 이름으로 적은 토큰"""
        exc = await rejected(mldsa_token("ML-DSA-65", "pq65", header_alg=header_alg))
        assert exc.detail.startswith("Invalid token")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "broken",
        [
            lambda jwk: {k: v for k, v in jwk.items() if k != "alg"},
            lambda jwk: {k: v for k, v in jwk.items() if k != "pub"},
            lambda jwk: {**jwk, "pub": jwk["pub"][:-8]},
            lambda jwk: {**jwk, "pub": akp_jwk("ML-DSA-44", "x")["pub"]},
            lambda jwk: {**jwk, "alg": "ML-DSA-99"},
        ],
        ids=["alg_없음", "pub_없음", "pub이_짧음", "pub이_다른_크기", "모르는_alg"],
    )
    async def test_형식이_틀린_AKP_키로는_401이고_같은_JWKS의_다른_키는_그대로_쓴다(self, issuer, broken):
        issuer.keys = [broken(akp_jwk("ML-DSA-65", "pq65")), rsa_jwk("rsa"), akp_jwk("ML-DSA-44", "pq44")]

        exc = await rejected(mldsa_token("ML-DSA-65", "pq65"))

        assert exc.detail.startswith("Invalid token")
        assert (await verify(rs256_token("rsa")))["sub"] == "pq-user"
        assert (await verify(mldsa_token("ML-DSA-44", "pq44")))["sub"] == "pq-user"

    def test_JWKS의_priv_멤버는_키에_남기지_않는다(self):
        import app.core.auth.mldsa  # noqa: F401  AKP 키를 joserfc에 등록한다

        jwk = {**akp_jwk("ML-DSA-65", "pq65"), "priv": _b64(b"\x00" * 32)}
        key = KeySet.import_key_set({"keys": [jwk]}).keys[0]

        assert "priv" not in key.as_dict()
        assert "priv" not in key.dict_value
        assert key.is_private is False


class TestMlDsaAlgorithmSetting:
    """OIDC_JWT_ALGORITHMS"""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "allowed",
        [["RS256", "RS384", "RS512", "ES256", "ES384", "ES512"], ["ML-DSA-44", "ML-DSA-87"]],
        ids=["기본값", "다른_ML_DSA만"],
    )
    async def test_설정에_없는_ML_DSA_토큰은_401이다(self, issuer, mock_settings, allowed):
        mock_settings.oidc_jwt_algorithms = allowed
        exc = await rejected(mldsa_token("ML-DSA-65", "pq65"))
        assert exc.detail.startswith("Invalid token")

    @pytest.mark.asyncio
    async def test_ML_DSA만_받으면_RS256_토큰은_401이고_ML_DSA_토큰은_통과한다(self, issuer, mock_settings):
        mock_settings.oidc_jwt_algorithms = ["ML-DSA-65"]
        issuer.keys = [rsa_jwk("rsa"), akp_jwk("ML-DSA-65", "pq65")]

        exc = await rejected(rs256_token("rsa"))

        assert exc.detail.startswith("Invalid token")
        assert (await verify(mldsa_token("ML-DSA-65", "pq65")))["sub"] == "pq-user"

    @pytest.mark.asyncio
    async def test_RSA와_AKP_키가_함께_있는_JWKS로_두_토큰_모두_통과한다(self, issuer):
        issuer.keys = [rsa_jwk("rsa"), akp_jwk("ML-DSA-65", "pq65")]

        assert (await verify(rs256_token("rsa")))["sub"] == "pq-user"
        assert (await verify(mldsa_token("ML-DSA-65", "pq65")))["sub"] == "pq-user"


class TestMlDsaKeyRotation:
    """모르는 kid의 다시 받기와 캐시"""

    @pytest.mark.asyncio
    async def test_모르는_kid면_JWKS를_한_번_다시_받아_새_AKP_키로_통과한다(self, issuer):
        from app.core.auth import OIDCClient

        issuer.keys = [rsa_jwk("rsa")]
        client = OIDCClient()
        assert (await client.verify_token(rs256_token("rsa")))["sub"] == "pq-user"

        issuer.keys = [rsa_jwk("rsa"), akp_jwk("ML-DSA-65", "pq65-new")]
        claims = await client.verify_token(mldsa_token("ML-DSA-65", "pq65-new"))
        await client.verify_token(mldsa_token("ML-DSA-65", "pq65-new"))

        assert claims["sub"] == "pq-user"
        assert issuer.jwks_fetches == 2

    @pytest.mark.asyncio
    async def test_다시_받은_JWKS에도_kid가_없으면_401이다(self, issuer):
        exc = await rejected(mldsa_token("ML-DSA-65", "unknown"))

        assert exc.detail.startswith("Invalid token")
        assert issuer.jwks_fetches == 2


class TestMlDsaClaims:
    """클레임 확인은 RS256 토큰과 같다"""

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "claims",
        [
            {"exp": int(time.time()) - 60},
            {"iss": "https://other-issuer.example.com"},
            {"aud": "other-client"},
        ],
        ids=["만료", "다른_iss", "다른_aud"],
    )
    @pytest.mark.parametrize("alg", ["ML-DSA-65", "ML-DSA-44"])
    async def test_클레임이_틀린_ML_DSA_토큰은_RS256_토큰과_같은_응답으로_실패한다(self, issuer, claims, alg):
        issuer.keys = [rsa_jwk("rsa"), akp_jwk(alg, KID[alg])]

        classical = await rejected(rs256_token("rsa", _claims(**claims)))
        post_quantum = await rejected(mldsa_token(alg, KID[alg], claims=_claims(**claims)))

        assert (post_quantum.status_code, post_quantum.detail) == (classical.status_code, classical.detail)
