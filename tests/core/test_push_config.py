"""Web Push 설정 (app/core/config.py VAPID_*, APP_BASE_URL, PUSH_*, NOTIFICATION_*)과 키 생성 스크립트

맞지 않는 값은 기동(Settings 생성) 때 거절한다.
"""
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "generate_vapid_keys.py"


def _generate() -> dict[str, str]:
    output = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True, text=True, check=True).stdout
    return dict(line.split("=", 1) for line in output.splitlines())


@pytest.fixture(scope="module")
def keys() -> dict[str, str]:
    return _generate()


@pytest.fixture
def push(monkeypatch, keys):
    """푸시를 켠 설정을 기본으로 두고, 넘긴 값만 바꿔 Settings를 만든다"""
    for name in ("PUSH_ENDPOINT_ALLOWED_HOSTS", "PUSH_SUBSCRIPTION_LIMIT", "NOTIFICATION_INSTANT_HOURLY_LIMIT"):
        monkeypatch.delenv(name, raising=False)

    def make(**values) -> Settings:
        base = {**keys, "VAPID_SUBJECT": "mailto:admin@example.com", "APP_BASE_URL": "https://app.example.com"}
        return Settings(_env_file=None, **{**base, **values})
    return make


def test_스크립트가_출력한_키를_넣으면_푸시가_켜진다(push, keys):
    settings = push()

    assert settings.push_enabled is True
    assert settings.VAPID_PUBLIC_KEY == keys["VAPID_PUBLIC_KEY"]


def test_스크립트는_실행할_때마다_다른_키를_만든다(keys):
    assert _generate() != keys


@pytest.mark.parametrize("name", ["VAPID_PUBLIC_KEY", "VAPID_PRIVATE_KEY", "VAPID_SUBJECT"])
def test_VAPID_값이_하나라도_비면_푸시가_꺼지고_기동한다(push, name):
    assert push(**{name: ""}).push_enabled is False


@pytest.mark.parametrize("subject", [
    "mailto:admin@example.com", "https://example.com", "https://example.com/contact?a=1", "https://example.com:8443",
])
def test_subject는_mailto_주소와_https_주소를_받는다(push, subject):
    assert push(VAPID_SUBJECT=subject).push_enabled is True


@pytest.mark.parametrize("subject", [
    "admin@example.com", "mailto:", "mailto:admin", "http://example.com", "https://", "https:///contact",
    "mailto: admin@example.com", "mailto:<admin@example.com>", "mailto:admin@example.com ", " https://example.com",
    "mailto:admin@example.com\n",
])
def test_subject의_형식이_맞지_않으면_기동하지_않는다(push, subject):
    with pytest.raises(ValidationError, match="VAPID_SUBJECT는"):
        push(VAPID_SUBJECT=subject)


def test_푸시가_꺼져_있어도_subject의_형식은_확인한다():
    with pytest.raises(ValidationError, match="VAPID_SUBJECT는"):
        Settings(_env_file=None, VAPID_SUBJECT="admin@example.com")


def test_두_키가_짝이_아니면_기동하지_않는다(push):
    with pytest.raises(ValidationError, match="짝이 맞는 키"):
        push(VAPID_PRIVATE_KEY=_generate()["VAPID_PRIVATE_KEY"])


@pytest.mark.parametrize("private_key", ["x", "not-a-key", "A" * 43, "키"])
def test_읽을_수_없는_개인_키면_기동하지_않는다(push, private_key):
    with pytest.raises(ValidationError, match="짝이 맞는 키"):
        push(VAPID_PRIVATE_KEY=private_key)


def test_푸시를_켰는데_앱_주소가_없으면_기동하지_않는다(push):
    with pytest.raises(ValidationError, match="APP_BASE_URL이 필요합니다"):
        push(APP_BASE_URL="")


@pytest.mark.parametrize("url", ["app.example.com", "javascript:alert(1)", "https://app.example.com/a b"])
def test_앱_주소가_http_주소가_아니면_기동하지_않는다(push, url):
    with pytest.raises(ValidationError, match="APP_BASE_URL"):
        push(APP_BASE_URL=url)


def test_허용_호스트는_콤마로_나누고_공백과_빈_항목을_빼고_소문자로_읽는다(push):
    settings = push(PUSH_ENDPOINT_ALLOWED_HOSTS=" Push.Example.com ,, *.EXAMPLE.net,")

    assert settings.push_endpoint_allowed_hosts == ["push.example.com", "*.example.net"]


def test_구독_수_상한은_1부터_받는다(push):
    assert push().PUSH_SUBSCRIPTION_LIMIT == 20
    assert push(PUSH_SUBSCRIPTION_LIMIT=1).PUSH_SUBSCRIPTION_LIMIT == 1
    with pytest.raises(ValidationError, match="PUSH_SUBSCRIPTION_LIMIT"):
        push(PUSH_SUBSCRIPTION_LIMIT=0)


def test_즉시_알림의_시간당_상한은_1부터_받는다(push):
    assert push().NOTIFICATION_INSTANT_HOURLY_LIMIT == 20
    assert push(NOTIFICATION_INSTANT_HOURLY_LIMIT=1).NOTIFICATION_INSTANT_HOURLY_LIMIT == 1
    with pytest.raises(ValidationError, match="NOTIFICATION_INSTANT_HOURLY_LIMIT"):
        push(NOTIFICATION_INSTANT_HOURLY_LIMIT=0)


def test_허용_호스트의_기본값으로_기동하고_비우면_아무_호스트도_없다(push):
    assert "*.push.apple.com" in push().push_endpoint_allowed_hosts
    assert push(PUSH_ENDPOINT_ALLOWED_HOSTS="").push_endpoint_allowed_hosts == []


@pytest.mark.parametrize("entry", [
    "*", "*.", "*.*.example.com", "push.*.example.com", "*push.example.com", ".example.com", "example.com.", "a..example.com",
    "https://fcm.googleapis.com", "fcm.googleapis.com:443", "fcm.googleapis.com/", "user@example.com",
    "exa mple.com", "-a.example.com", "a-.example.com", "푸시.example.com",
])
def test_허용_호스트에_호스트_이름이_아닌_항목이_있으면_기동하지_않는다(push, entry):
    with pytest.raises(ValidationError, match="PUSH_ENDPOINT_ALLOWED_HOSTS의 항목은"):
        push(PUSH_ENDPOINT_ALLOWED_HOSTS=f"fcm.googleapis.com,{entry}")


@pytest.mark.parametrize("entry", ["localhost", "a-b.example.com", "xn--vv4b153a.example.com", "*.example.com"])
def test_호스트_이름과_와일드카드_호스트_이름을_허용_호스트로_받는다(push, entry):
    assert push(PUSH_ENDPOINT_ALLOWED_HOSTS=entry).push_endpoint_allowed_hosts == [entry]
