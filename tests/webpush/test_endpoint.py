"""구독 endpoint 확인 (app/webpush/endpoint.py is_allowed_endpoint)"""
import pytest

import app.core.config as app_config
from app.webpush.endpoint import is_allowed_endpoint


@pytest.fixture(autouse=True)
def allowed_hosts(monkeypatch):
    monkeypatch.setattr(app_config.settings, "PUSH_ENDPOINT_ALLOWED_HOSTS", "push.example.com,*.push.example.net")


@pytest.mark.parametrize("endpoint", [
    "https://push.example.com/send/a",
    "https://PUSH.example.com/send/a",
    "https://push.example.com:443/send/a",
    "https://web.push.example.net/a",
    "https://a.b.push.example.net/a",
    "https://푸시.push.example.net/a",
    "https://xn--vv4b153a.push.example.net/a",
])
def test_허용한_호스트의_https_주소는_통과한다(endpoint):
    assert is_allowed_endpoint(endpoint) is True


@pytest.mark.parametrize("endpoint", [
    "https://other.example.com/a",
    "https://sub.push.example.com/a",
    "https://push.example.com.example.org/a",
    "https://push.example.net/a",
    "https://webpush.example.net/a",
    "https://.push.example.net/a",
    "https://a..push.example.net/a",
    "https://..push.example.net/a",
    "https://web.push.example.net./a",
    "https://xn--push-example.com/a",
    "https://푸시.example.com/a",
    "https://example.org/push.example.com",
    "https://127.0.0.1/a",
    "https://[::1]/a",
], ids=str)
def test_허용_목록에_없는_호스트는_통과하지_못한다(endpoint):
    assert is_allowed_endpoint(endpoint) is False


@pytest.mark.parametrize("endpoint", [
    "http://push.example.com/a",
    "ftp://push.example.com/a",
    "//push.example.com/a",
    "push.example.com/a",
    "https://push.example.com:8443/a",
    "https://user@push.example.com/a",
    "https://user:pass@push.example.com/a",
    "https://example.org\\@push.example.com/a",
    " https://push.example.com/a",
    "https://push.example.com/\n",
    "https://push.example.com/\ud800",
    "https://\ud800.push.example.net/a",
    "https://" + "가" * 80 + ".push.example.net/a",
    "https://[zz]/a",
    "https://",
    "",
], ids=repr)
def test_https가_아니거나_포트나_사용자_정보가_있거나_읽을_수_없는_주소는_통과하지_못한다(endpoint):
    assert is_allowed_endpoint(endpoint) is False


def test_허용_호스트를_비우면_모든_주소가_통과하지_못한다(monkeypatch):
    monkeypatch.setattr(app_config.settings, "PUSH_ENDPOINT_ALLOWED_HOSTS", "")

    assert is_allowed_endpoint("https://push.example.com/a") is False
