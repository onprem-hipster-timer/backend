"""Web Push 테스트가 함께 쓰는 VAPID 설정과, 받는 기기 역할을 하는 키"""
import json

import http_ece
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from py_vapid import Vapid02
from py_vapid.utils import b64urlencode, num_to_bytes

import app.core.config as app_config
from app.webpush.sender import PushMessage, SendResult, SubscriptionInfo


def _public(private_key: ec.EllipticCurvePrivateKey) -> str:
    return b64urlencode(private_key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))


def turn_push_on(monkeypatch: pytest.MonkeyPatch) -> None:
    vapid = Vapid02()
    vapid.generate_keys()
    values = {
        "VAPID_PUBLIC_KEY": _public(vapid.private_key),
        "VAPID_PRIVATE_KEY": b64urlencode(num_to_bytes(vapid.private_key.private_numbers().private_value, 32)),
        "VAPID_SUBJECT": "https://example.com/contact",
        "APP_BASE_URL": "https://app.example.com",
        "PUSH_ENDPOINT_ALLOWED_HOSTS": "push.example.com,*.push.example.net",
    }
    for name, value in values.items():
        monkeypatch.setattr(app_config.settings, name, value)


class Device:
    """구독의 키를 가진 받는 쪽"""

    def __init__(self, endpoint: str = "https://push.example.com/send/device"):
        self.endpoint = endpoint
        self._private_key = ec.generate_private_key(ec.SECP256R1())
        self._auth = b"0123456789abcdef"

    @property
    def keys(self) -> dict[str, str]:
        return {"p256dh": _public(self._private_key), "auth": b64urlencode(self._auth)}

    @property
    def subscription(self) -> SubscriptionInfo:
        return SubscriptionInfo(endpoint=self.endpoint, **self.keys)

    def decrypt(self, content: bytes) -> dict:
        return json.loads(http_ece.decrypt(content, private_key=self._private_key, auth_secret=self._auth))


class FakePushSender:
    """보낸 구독과 메시지를 기록하고 endpoint마다 정한 결과를 돌려준다 (정하지 않으면 ok)"""

    def __init__(self):
        self.sent: list[tuple[SubscriptionInfo, PushMessage]] = []
        self.results: dict[str, SendResult] = {}
        self.on_send = lambda: None

    def send(self, subscription: SubscriptionInfo, message: PushMessage) -> SendResult:
        self.sent.append((subscription, message))
        self.on_send()
        return self.results.get(subscription.endpoint, SendResult("ok", 201))

    def close(self) -> None:
        pass
