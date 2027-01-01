"""구독 endpoint 확인 (PUSH_ENDPOINT_ALLOWED_HOSTS). 구독을 등록할 때와 보내기 직전에 쓴다"""
import httpx

from app.core import config as app_config


def is_allowed_endpoint(endpoint: str) -> bool:
    """기본 포트의 https 주소이고, 사용자 정보가 없고, 호스트가 PUSH_ENDPOINT_ALLOWED_HOSTS에 있으면 True

    요청을 보내는 httpx와 같은 방식으로 주소를 읽는다.
    """
    try:
        url = httpx.URL(endpoint)
    except httpx.InvalidURL:
        return False
    if url.scheme != "https" or url.port is not None or url.userinfo:
        return False
    return any(
        url.host.endswith(allowed[1:]) if allowed.startswith("*.") else url.host == allowed
        for allowed in app_config.settings.push_endpoint_allowed_hosts
    )
