"""구독 endpoint 확인 (PUSH_ENDPOINT_ALLOWED_HOSTS). 구독을 등록할 때와 보내기 직전에 쓴다"""
import httpx

from app.core import config as app_config


def is_allowed_endpoint(endpoint: str) -> bool:
    """기본 포트의 https 주소이고, 사용자 정보가 없고, 호스트가 PUSH_ENDPOINT_ALLOWED_HOSTS에 있으면 True

    요청을 보내는 httpx와 같은 방식으로 주소를 읽고, 호스트는 요청에 쓰는 ASCII 표기(xn--)로 비교한다.
    """
    try:
        url = httpx.URL(endpoint)
    except (httpx.InvalidURL, UnicodeError):
        return False
    if url.scheme != "https" or url.port is not None or url.userinfo:
        return False
    host = url.raw_host.decode("ascii")
    return any(_matches(host, allowed) for allowed in app_config.settings.push_endpoint_allowed_hosts)


def _matches(host: str, allowed: str) -> bool:
    """allowed와 같은 호스트인지. allowed가 *.으로 시작하면 그 앞에 빈 label 없이 하나 이상 붙은 호스트인지"""
    if not allowed.startswith("*."):
        return host == allowed
    suffix = allowed[1:]
    return host.endswith(suffix) and all(host.removesuffix(suffix).split("."))
