"""
OAuth 2.0 client credentials 토큰

이 서버가 다른 서버를 부를 때 싣는 토큰을 발급자에게서 받는다. OIDC_ISSUER_URL discovery의 token_endpoint에
client_credentials(client_secret_post, audience)로 요청하고, expires_in이 끝나기 expiry_margin_seconds 전까지 프로세스
메모리에 두고 다시 쓴다.

테스트: tests/core/test_client_credentials.py, tests/core/test_kratos_admin.py
"""
import logging
import time

import httpx

from app.core.auth.client import oidc_client

logger = logging.getLogger(__name__)

# 토큰을 expires_in이 끝나기 이만큼(초) 전까지만 다시 쓴다
TOKEN_EXPIRY_MARGIN_SECONDS = 30


class ClientCredentials:
    """클라이언트 하나가 audience 하나로 받는 토큰. token()은 앱의 이벤트 루프에서, 나머지는 어느 스레드에서나 부른다"""

    def __init__(
            self, client_id: str, client_secret: str, audience: str,
            expiry_margin_seconds: float = TOKEN_EXPIRY_MARGIN_SECONDS,
    ):
        self._client_id = client_id
        self._client_secret = client_secret
        self._audience = audience
        self._expiry_margin_seconds = expiry_margin_seconds
        # (access token, 다시 쓸 수 있는 마지막 시각(time.monotonic))
        self._token: tuple[str, float] | None = None

    def cached(self) -> str | None:
        """가진 토큰. 없거나 만료가 가까우면 None"""
        token = self._token
        return None if token is None or time.monotonic() >= token[1] else token[0]

    async def token(self) -> str | None:
        """가진 토큰이나 새로 받은 토큰. 받지 못하면 경고를 남기고 None"""
        cached = self.cached()
        if cached is not None:
            return cached
        requested = await self._request()
        if requested is None:
            return None
        self._token = requested
        return requested[0]

    def discard(self) -> None:
        """가진 토큰을 버린다 (다음 호출이 새로 받는다)"""
        self._token = None

    async def _request(self) -> tuple[str, float] | None:
        try:
            token_endpoint = (await oidc_client.get_metadata()).get("token_endpoint")
        except (httpx.HTTPError, ValueError):
            return self._failed("discovery를 읽지 못함")
        if not isinstance(token_endpoint, str) or not token_endpoint:
            return self._failed("discovery에 token_endpoint가 없음")
        form = {
            "grant_type": "client_credentials",
            "client_id": self._client_id,
            "client_secret": self._client_secret,
            "audience": self._audience,
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=3.0)) as client:
                response = await client.post(token_endpoint, data=form)
        except httpx.HTTPError as error:
            return self._failed(type(error).__name__)
        if response.status_code != 200:
            return self._failed(f"status={response.status_code}")
        try:
            body = response.json()
        except ValueError:
            body = None
        access_token = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(access_token, str) or not access_token:
            return self._failed("응답에 access_token이 없음")
        expires_in = body.get("expires_in")
        lifetime = expires_in if isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool) else 0
        return access_token, time.monotonic() + lifetime - self._expiry_margin_seconds

    def _failed(self, reason: str) -> None:
        logger.warning("client_credentials 토큰 요청 실패 client_id=%s: %s", self._client_id, reason)
