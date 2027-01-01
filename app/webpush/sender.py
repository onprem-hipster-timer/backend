"""
Web Push 전송

구독 하나에 메시지 하나를 보낸다. 본문은 선언형 웹 푸시(Declarative Web Push) JSON이고, 구독의 키로 암호화한다.

- 암호화 `http-ece`(aes128gcm), 서명 `py-vapid`, 요청 `httpx`
- 다시 시도하지 않는다. 푸시 서버의 응답을 SendResult로 옮겨 돌려주고, 처리는 부른 쪽이 정한다

테스트: tests/webpush/test_sender.py
"""
import base64
import hashlib
import json
import logging
import time
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Literal, Protocol

import http_ece
import httpx
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02
from py_vapid.utils import b64urldecode

from app.core import config as app_config
from app.webpush.endpoint import is_allowed_endpoint

logger = logging.getLogger(__name__)

# 연결, 쓰기, 읽기 각각의 시간 제한
PUSH_TIMEOUT_SECONDS = 5.0
# VAPID 토큰의 유효 시간. 푸시 서버는 24시간을 넘는 토큰을 거절한다
VAPID_TOKEN_SECONDS = 12 * 60 * 60
# 푸시 서버가 크기 때문에 거절하지 않는 본문은 4096바이트까지다. 글자마다 4바이트여도 주소와 tag를 더해 그 안에 든다
TITLE_MAX_LENGTH = 100
BODY_MAX_LENGTH = 400


@dataclass(frozen=True)
class SubscriptionInfo:
    endpoint: str
    p256dh: str
    auth: str


@dataclass(frozen=True)
class PushMessage:
    title: str
    body: str
    url: str  # 알림을 눌렀을 때 열 절대 주소
    tag: str  # 기기 화면에서 같은 tag의 알림을 바꾼다
    ttl: int  # 푸시 서버가 오프라인인 기기를 기다리는 시간(초)
    urgency: Literal["very-low", "low", "normal", "high"]
    topic: str  # 푸시 서버에 남아 있는 같은 topic의 메시지를 바꾼다 (topic_for)


@dataclass(frozen=True)
class SendResult:
    """ok: 접수됨, gone: 구독이 없어짐, retry: 일시 오류, rejected: 요청이 잘못됨"""
    outcome: Literal["ok", "gone", "retry", "rejected"]
    status: int | None = None
    retry_after: float | None = None  # 다시 보낼 수 있을 때까지의 시간(초)


class PushSender(Protocol):
    def send(self, subscription: SubscriptionInfo, message: PushMessage) -> SendResult: ...  # 예외를 던지지 않는다

    def close(self) -> None: ...


def topic_for(dedupe_key: str) -> str:
    """dedupe_key의 해시로 만든 Topic (URL-safe Base64 32자). 암호화되지 않는 헤더라 원문을 넣지 않는다"""
    return base64.urlsafe_b64encode(hashlib.sha256(dedupe_key.encode()).digest())[:32].decode()


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _payload(message: PushMessage) -> bytes:
    return json.dumps(
        {
            "web_push": 8030,
            "notification": {
                "title": _shorten(message.title, TITLE_MAX_LENGTH),
                "body": _shorten(message.body, BODY_MAX_LENGTH),
                "navigate": message.url,
                "tag": message.tag,
            },
        },
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode()


def _encrypt(subscription: SubscriptionInfo, payload: bytes) -> bytes:
    return http_ece.encrypt(
        payload,
        private_key=ec.generate_private_key(ec.SECP256R1()),
        dh=b64urldecode(subscription.p256dh.encode()),
        auth_secret=b64urldecode(subscription.auth.encode()),
        version="aes128gcm",
    )


def _retry_after(value: str | None) -> float | None:
    """Retry-After 헤더(초 또는 HTTP 날짜)를 남은 초로 읽는다. 없거나 읽을 수 없으면 None"""
    if value is None:
        return None
    try:
        seconds = float(int(value)) if value.isdecimal() else parsedate_to_datetime(value).timestamp() - time.time()
    except (ValueError, OverflowError):
        return None
    return max(seconds, 0.0)


def _to_result(response: httpx.Response) -> SendResult:
    status = response.status_code
    if response.is_success:
        return SendResult("ok", status)
    if status in (404, 410):
        return SendResult("gone", status)
    if status == 429 or status >= 500:
        return SendResult("retry", status, _retry_after(response.headers.get("Retry-After")))
    return SendResult("rejected", status)


def _make_client() -> httpx.Client:
    return httpx.Client(timeout=PUSH_TIMEOUT_SECONDS, follow_redirects=False)


class WebPushSender:
    """VAPID 키로 서명해 푸시 서버로 보낸다"""

    def __init__(self, private_key: str, subject: str):
        self._vapid = Vapid02.from_string(private_key)
        # py-vapid의 subject 검사는 경로가 있는 https 주소를 거절한다. 형식은 설정(VAPID_SUBJECT)이 확인한다
        self._vapid.conf = {"no-strict": True}
        self._subject = subject
        self._client = _make_client()

    def send(self, subscription: SubscriptionInfo, message: PushMessage) -> SendResult:
        try:
            result = self._send(subscription, message)
        except httpx.TransportError as exc:
            logger.warning("web_push_failed outcome=retry error=%s", type(exc).__name__)
            return SendResult("retry")
        except Exception:
            logger.exception("web_push_failed outcome=rejected")
            return SendResult("rejected")
        if result.outcome != "ok":
            logger.warning("web_push_failed outcome=%s status=%s", result.outcome, result.status)
        return result

    def _send(self, subscription: SubscriptionInfo, message: PushMessage) -> SendResult:
        if not is_allowed_endpoint(subscription.endpoint):
            return SendResult("rejected")
        response = self._client.post(
            subscription.endpoint,
            content=_encrypt(subscription, _payload(message)),
            headers={
                "Authorization": self._authorization(subscription.endpoint),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(message.ttl),
                "Urgency": message.urgency,
                "Topic": message.topic,
            },
        )
        return _to_result(response)

    def _authorization(self, endpoint: str) -> str:
        claims = {
            "aud": f"https://{httpx.URL(endpoint).raw_host.decode('ascii')}",
            "sub": self._subject,
            "exp": int(time.time()) + VAPID_TOKEN_SECONDS,
        }
        return self._vapid.sign(claims)["Authorization"]

    def close(self) -> None:
        self._client.close()


def create_push_sender() -> PushSender:
    """VAPID 설정으로 만든 PushSender (settings.push_enabled일 때만 부른다)"""
    settings = app_config.settings
    return WebPushSender(settings.VAPID_PRIVATE_KEY, settings.VAPID_SUBJECT)
