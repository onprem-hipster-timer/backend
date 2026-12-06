"""
Kratos admin API 클라이언트

탈퇴 신청 때 세션 폐기, 파기 때 identity 삭제, 미인증 가입 정리 때 identity 목록 조회에 쓴다. JWT sub가 Kratos identity id다.
게스트(app/domain/guest)는 identity 생성·삭제에 쓴다.
HIPSTER_TIMER_AUTH_ADMIN_URL(인증 서버의 /identity/ 주소, 예: https://auth.example.com/identity/)이 비어 있으면 호출하지 않는다.
admin 경로(/admin/identities...)는 그 주소의 경로 아래로 간다.

identity를 지우기 전에 같은 주소 아래에서 그 계정의 OAuth2 승인 세션(DELETE /admin/oauth2/auth/sessions/consent?subject=<id>&all=true)과
로그인 세션(DELETE /admin/oauth2/auth/sessions/login?subject=<id>)을 차례로 폐기한다. 앱에 발급한 토큰이 계정보다 오래 남지 않게 하려는
것이다. 둘 중 하나라도 204가 아니거나 요청이 실패하면 identity를 지우지 않고 실패로 돌려준다(다음 시도는 승인 세션부터 다시 한다).

HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID를 설정하면 admin 요청마다 Authorization: Bearer 토큰을 싣는다. 토큰은 OIDC_ISSUER_URL discovery의
token_endpoint에 client_credentials(client_secret_post, audience는 HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE)로 받고, expires_in이 끝나기
TOKEN_EXPIRY_MARGIN_SECONDS 전까지 프로세스 메모리에 두고 다시 쓴다. admin API가 401로 답하면 토큰을 버린다(그 요청은
다시 보내지 않는다). 토큰을 받지 못하면 admin 요청 없이 각 함수의 실패 값을 돌려준다.
(https://onprem-hipster-timer.github.io/auth/features/admin-api/)

테스트: tests/core/test_kratos_admin.py
"""
import logging
import time
from urllib.parse import quote

import httpx

import app.core.config as app_config
from app.core.auth.client import oidc_client

logger = logging.getLogger(__name__)

# 토큰을 expires_in이 끝나기 이만큼(초) 전까지만 다시 쓴다
TOKEN_EXPIRY_MARGIN_SECONDS = 30

# (access token, 다시 쓸 수 있는 마지막 시각(time.monotonic))
_token: tuple[str, float] | None = None


def _make_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_URL,
        timeout=httpx.Timeout(15.0, connect=3.0),
    )


def _make_token_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=3.0))


async def _request_token() -> tuple[str, float] | None:
    """token_endpoint에서 client_credentials로 토큰을 받는다. 받지 못하면 경고를 남기고 None"""
    settings = app_config.settings
    try:
        token_endpoint = (await oidc_client.get_metadata()).get("token_endpoint")
    except (httpx.HTTPError, ValueError):
        logger.warning("Kratos admin 토큰 요청 실패: discovery를 읽지 못함")
        return None
    if not isinstance(token_endpoint, str) or not token_endpoint:
        logger.warning("Kratos admin 토큰 요청 실패: discovery에 token_endpoint가 없음")
        return None
    form = {
        "grant_type": "client_credentials",
        "client_id": settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID,
        "client_secret": settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET,
        "audience": settings.HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE,
    }
    try:
        async with _make_token_client() as client:
            response = await client.post(token_endpoint, data=form)
    except httpx.HTTPError as error:
        logger.warning("Kratos admin 토큰 요청 실패: %s", type(error).__name__)
        return None
    if response.status_code != 200:
        logger.warning("Kratos admin 토큰 요청 실패: status=%s", response.status_code)
        return None
    try:
        body = response.json()
    except ValueError:
        body = None
    access_token = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(access_token, str) or not access_token:
        logger.warning("Kratos admin 토큰 요청 실패: 응답에 access_token이 없음")
        return None
    expires_in = body.get("expires_in")
    lifetime = expires_in if isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool) else 0
    return access_token, time.monotonic() + lifetime - TOKEN_EXPIRY_MARGIN_SECONDS


async def _auth_headers() -> dict[str, str] | None:
    """admin 요청에 실을 헤더. HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID가 비어 있으면 빈 dict, 토큰을 받지 못하면 None"""
    global _token
    if not app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID:
        return {}
    token = _token
    if token is None or time.monotonic() >= token[1]:
        token = await _request_token()
        if token is None:
            return None
        _token = token
    return {"Authorization": f"Bearer {token[0]}"}


def _check_unauthorized(response: httpx.Response) -> None:
    """admin API가 401이면 가진 토큰을 버린다 (다음 호출이 새로 받는다)"""
    global _token
    if response.status_code == 401:
        _token = None


def _identity_path(identity_id: str) -> str:
    return f"/admin/identities/{quote(identity_id, safe='')}"


async def revoke_sessions(identity_id: str) -> bool:
    """identity의 모든 세션 폐기. 성공(identity가 없는 404 포함)하면 True, 실패는 로그만 남기고 False."""
    if not app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_URL:
        logger.warning("HIPSTER_TIMER_AUTH_ADMIN_URL이 비어 있어 세션을 폐기하지 않음")
        return False
    headers = await _auth_headers()
    if headers is None:
        return False
    try:
        async with _make_client() as client:
            response = await client.delete(f"{_identity_path(identity_id)}/sessions", headers=headers)
    except httpx.HTTPError:
        logger.warning("Kratos 세션 폐기 요청 실패", exc_info=True)
        return False
    _check_unauthorized(response)
    if response.status_code in (204, 404):
        return True
    logger.warning("Kratos 세션 폐기 실패: status=%s", response.status_code)
    return False


async def _revoke_oauth2_sessions(client: httpx.AsyncClient, identity_id: str, headers: dict[str, str]) -> bool:
    """identity의 OAuth2 승인 세션(앱에 발급한 토큰 포함)과 로그인 세션을 차례로 폐기한다. 둘 다 204면 True.
    폐기할 세션이 없어도 204다."""
    for path, params in (
        ("/admin/oauth2/auth/sessions/consent", {"subject": identity_id, "all": "true"}),
        ("/admin/oauth2/auth/sessions/login", {"subject": identity_id}),
    ):
        response = await client.delete(path, params=params, headers=headers)
        _check_unauthorized(response)
        if response.status_code != 204:
            logger.warning("OAuth2 세션 폐기 실패: path=%s status=%s", path, response.status_code)
            return False
    return True


async def delete_identity(identity_id: str) -> bool:
    """OAuth2 세션을 폐기한 뒤 identity 삭제. 성공하거나 identity가 이미 없으면(404) True, 실패하면 False.
    세션 폐기가 실패하면 identity를 지우지 않는다."""
    if not app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_URL:
        logger.warning("HIPSTER_TIMER_AUTH_ADMIN_URL이 비어 있어 identity를 삭제하지 않음")
        return False
    headers = await _auth_headers()
    if headers is None:
        return False
    try:
        async with _make_client() as client:
            if not await _revoke_oauth2_sessions(client, identity_id, headers):
                return False
            response = await client.delete(_identity_path(identity_id), headers=headers)
    except httpx.HTTPError:
        logger.warning("Kratos identity 삭제 요청 실패", exc_info=True)
        return False
    _check_unauthorized(response)
    if response.status_code in (204, 404):
        return True
    logger.warning("Kratos identity 삭제 실패: status=%s", response.status_code)
    return False


async def list_identities() -> list[dict] | None:
    """모든 identity를 페이지를 따라가며 읽는다. 실패하면 None."""
    if not app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_URL:
        return None
    headers = await _auth_headers()
    if headers is None:
        return None
    identities: list[dict] = []
    url: str | None = "/admin/identities?page_size=250"
    try:
        async with _make_client() as client:
            while url:
                response = await client.get(url, headers=headers)
                _check_unauthorized(response)
                if response.status_code != 200:
                    logger.warning("Kratos identity 목록 조회 실패: status=%s", response.status_code)
                    return None
                identities.extend(response.json())
                url = response.links.get("next", {}).get("url")
    except httpx.HTTPError:
        logger.warning("Kratos identity 목록 조회 요청 실패", exc_info=True)
        return None
    return identities


async def create_identity(
        schema_id: str,
        traits: dict,
        password: str,
        verified_addresses: tuple[str, ...] = (),
) -> dict | None:
    """비밀번호 자격 증명을 가진 identity를 만든다. 만든 identity, 실패하면 None.

    admin API로 만들면 Kratos 비밀번호 정책이 적용되지 않는다. verified_addresses는 인증을 마친
    이메일 주소로 넣는다(schema에서 verification via email인 trait의 값이어야 한다).
    """
    if not app_config.settings.HIPSTER_TIMER_AUTH_ADMIN_URL:
        return None
    headers = await _auth_headers()
    if headers is None:
        return None
    body = {
        "schema_id": schema_id,
        "traits": traits,
        "state": "active",
        "credentials": {"password": {"config": {"password": password}}},
    }
    if verified_addresses:
        body["verifiable_addresses"] = [
            {"value": address, "via": "email", "verified": True, "status": "completed"}
            for address in verified_addresses
        ]
    try:
        async with _make_client() as client:
            response = await client.post("/admin/identities", json=body, headers=headers)
    except httpx.HTTPError:
        logger.warning("Kratos identity 생성 요청 실패", exc_info=True)
        return None
    _check_unauthorized(response)
    if response.status_code != 201:
        logger.warning("Kratos identity 생성 실패: status=%s", response.status_code)
        return None
    return response.json()
