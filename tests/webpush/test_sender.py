"""
Web Push 전송 테스트 (app/webpush/sender.py)

httpx.MockTransport가 푸시 서버 역할을 하고 받은 요청을 기록한다. 본문은 기기의 개인 키로 풀어 확인한다.
"""
import base64
import json
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from py_vapid import Vapid02

import app.core.config as app_config
from app.webpush import sender as sender_module
from app.webpush.sender import PushMessage, SendResult, create_push_sender, topic_for
from tests.webpush.helpers import Device, turn_push_on

MESSAGE = PushMessage(
    title="집중 시간이 끝났어요",
    body="알고리즘 공부 · 25분",
    url="https://app.example.com/#/timer",
    tag="timer-finished-1",
    ttl=600,
    urgency="high",
    topic=topic_for("timer:1:finished"),
)


class PushServer:
    """받은 요청을 기록하고 respond가 돌려준 응답을 준다"""

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.respond = lambda request: httpx.Response(201)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self.respond(request)


@pytest.fixture
def server(monkeypatch):
    turn_push_on(monkeypatch)
    fake = PushServer()
    make_client = sender_module._make_client

    def make_mock_client():
        client = make_client()
        client._transport = httpx.MockTransport(fake)
        client._mounts = {}
        return client

    monkeypatch.setattr(sender_module, "_make_client", make_mock_client)
    return fake


@pytest.fixture
def sender(server):
    sender = create_push_sender()
    yield sender
    sender.close()


@pytest.fixture
def device():
    return Device()


class TestRequest:
    def test_보내면_구독의_endpoint로_헤더를_갖춘_POST가_나간다(self, server, sender, device):
        assert sender.send(device.subscription, MESSAGE) == SendResult("ok", 201)

        [request] = server.requests
        assert (request.method, str(request.url)) == ("POST", device.endpoint)
        assert request.headers["TTL"] == "600"
        assert request.headers["Urgency"] == "high"
        assert request.headers["Topic"] == MESSAGE.topic
        assert request.headers["Content-Encoding"] == "aes128gcm"

    def test_TTL이_0이어도_헤더를_넣는다(self, server, sender, device):
        sender.send(device.subscription, replace(MESSAGE, ttl=0))

        assert server.requests[0].headers["TTL"] == "0"

    def test_VAPID_토큰은_설정한_공개_키로_확인되고_푸시_서버_주소와_연락처와_24시간_안의_만료를_담는다(self, server, sender):
        sender.send(Device("https://web.push.example.net/a?b=1").subscription, MESSAGE)

        authorization = server.requests[0].headers["Authorization"]
        assert Vapid02.verify(authorization)
        scheme, parameters = authorization.split(" ", 1)
        fields = dict(part.split("=", 1) for part in parameters.split(","))
        claims = json.loads(base64.urlsafe_b64decode(fields["t"].split(".")[1] + "=="))
        assert scheme == "vapid"
        assert fields["k"] == app_config.settings.VAPID_PUBLIC_KEY
        assert claims["aud"] == "https://web.push.example.net"
        assert claims["sub"] == "https://example.com/contact"
        assert time.time() < claims["exp"] < time.time() + 24 * 60 * 60


    def test_국제화_도메인이면_요청한_호스트의_ASCII_표기를_토큰에_담는다(self, server, sender):
        sender.send(Device("https://푸시.push.example.net/a").subscription, MESSAGE)

        [request] = server.requests
        token = request.headers["Authorization"].split("t=", 1)[1]
        claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))
        assert request.headers["Host"] == "xn--vv4b153a.push.example.net"
        assert claims["aud"] == "https://xn--vv4b153a.push.example.net"


class TestPayload:
    def test_기기의_키로_풀면_선언형_웹_푸시_JSON이다(self, server, sender, device):
        sender.send(device.subscription, MESSAGE)

        content = server.requests[0].content
        assert MESSAGE.title.encode() not in content
        assert device.decrypt(content) == {
            "web_push": 8030,
            "notification": {
                "title": "집중 시간이 끝났어요",
                "body": "알고리즘 공부 · 25분",
                "navigate": "https://app.example.com/#/timer",
                "tag": "timer-finished-1",
            },
        }

    def test_같은_메시지를_두_번_보내도_암호문이_다르다(self, server, sender, device):
        sender.send(device.subscription, MESSAGE)
        sender.send(device.subscription, MESSAGE)

        first, second = (request.content for request in server.requests)
        assert first != second

    def test_제목과_본문이_한도까지면_그대로_보낸다(self, server, sender, device):
        sender.send(device.subscription, replace(MESSAGE, title="가" * 100, body="나" * 400))

        notification = device.decrypt(server.requests[0].content)["notification"]
        assert (notification["title"], notification["body"]) == ("가" * 100, "나" * 400)

    def test_제목과_본문이_한도를_넘으면_말줄임표로_자른다(self, server, sender, device):
        sender.send(device.subscription, replace(MESSAGE, title="가" * 101, body="나" * 401))

        notification = device.decrypt(server.requests[0].content)["notification"]
        assert (notification["title"], notification["body"]) == ("가" * 99 + "…", "나" * 399 + "…")

    def test_4바이트_글자로_가득_채운_긴_메시지도_암호화한_본문이_4096바이트를_넘지_않는다(self, server, sender, device):
        url = "https://app.example.com/#/" + "a" * 300

        sender.send(device.subscription, replace(MESSAGE, title="😀" * 5000, body="😀" * 5000, url=url))

        content = server.requests[0].content
        assert len(content) <= 4096
        assert device.decrypt(content)["notification"]["navigate"] == url


class TestTopic:
    def test_같은_키는_같은_topic이고_다른_키는_다른_topic이다(self):
        assert topic_for("timer:1:finished") == topic_for("timer:1:finished")
        assert topic_for("timer:1:finished") != topic_for("timer:2:finished")

    @pytest.mark.parametrize("key", ["", "a", "친구:" + "1" * 500])
    def test_키의_길이와_글자에_상관없이_URL_safe_Base64_32자_이하다(self, key):
        topic = topic_for(key)

        assert 0 < len(topic) <= 32
        assert set(topic) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")


class TestResponse:
    @pytest.mark.parametrize("status,outcome", [
        (200, "ok"), (201, "ok"), (202, "ok"),
        (404, "gone"), (410, "gone"),
        (429, "retry"), (500, "retry"), (502, "retry"), (503, "retry"),
        (400, "rejected"), (401, "rejected"), (403, "rejected"), (413, "rejected"),
    ])
    def test_응답_상태마다_결과가_정해진다(self, server, sender, device, status, outcome):
        server.respond = lambda request: httpx.Response(status)

        assert sender.send(device.subscription, MESSAGE) == SendResult(outcome, status)
        assert len(server.requests) == 1

    @pytest.mark.parametrize("status", [301, 302, 307, 308])
    def test_리다이렉트_응답이면_따라가지_않고_rejected다(self, server, sender, device, status):
        server.respond = lambda request: httpx.Response(status, headers={"Location": "https://push.example.com/other"})

        assert sender.send(device.subscription, MESSAGE) == SendResult("rejected", status)
        assert [str(request.url) for request in server.requests] == [device.endpoint]

    @pytest.mark.parametrize("error", [httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.RemoteProtocolError])
    def test_푸시_서버에_닿지_못하면_예외_없이_retry다(self, server, sender, device, error):
        def fail(request):
            raise error("network")
        server.respond = fail

        assert sender.send(device.subscription, MESSAGE) == SendResult("retry")

    def test_요청에는_짧은_시간_제한이_붙는다(self, server, sender, device):
        sender.send(device.subscription, MESSAGE)

        timeouts = server.requests[0].extensions["timeout"]
        assert all(value is not None and value <= 10 for value in timeouts.values())


class TestRetryAfter:
    @pytest.mark.parametrize("status", [429, 503])
    @pytest.mark.parametrize("value,seconds", [("120", 120.0), ("0", 0.0)])
    def test_초로_적은_값을_읽는다(self, server, sender, device, status, value, seconds):
        server.respond = lambda request: httpx.Response(status, headers={"Retry-After": value})

        assert sender.send(device.subscription, MESSAGE) == SendResult("retry", status, seconds)

    def test_날짜로_적은_값은_남은_초로_읽는다(self, server, sender, device):
        at = format_datetime(datetime.now(UTC) + timedelta(seconds=90), usegmt=True)
        server.respond = lambda request: httpx.Response(503, headers={"Retry-After": at})

        assert sender.send(device.subscription, MESSAGE).retry_after == pytest.approx(90, abs=5)

    def test_지난_날짜는_0초다(self, server, sender, device):
        at = format_datetime(datetime.now(UTC) - timedelta(hours=1), usegmt=True)
        server.respond = lambda request: httpx.Response(503, headers={"Retry-After": at})

        assert sender.send(device.subscription, MESSAGE).retry_after == 0

    @pytest.mark.parametrize("value", ["soon", "-5", "", "nan", "9" * 400])
    def test_읽을_수_없는_값이면_retry이고_시간은_없다(self, server, sender, device, value):
        server.respond = lambda request: httpx.Response(429, headers={"Retry-After": value})

        assert sender.send(device.subscription, MESSAGE) == SendResult("retry", 429)


class TestNotRequested:
    @pytest.mark.parametrize("endpoint", [
        "https://other.example.com/a", "http://push.example.com/a", "https://push.example.com:8443/a", "not a url",
    ])
    def test_허용하지_않는_endpoint면_요청하지_않고_rejected다(self, server, sender, endpoint):
        assert sender.send(Device(endpoint).subscription, MESSAGE) == SendResult("rejected")
        assert server.requests == []

    def test_허용_호스트를_줄이면_다음_전송부터_요청하지_않는다(self, server, sender, device, monkeypatch):
        assert sender.send(device.subscription, MESSAGE).outcome == "ok"
        monkeypatch.setattr(app_config.settings, "PUSH_ENDPOINT_ALLOWED_HOSTS", "other.example.com")

        assert sender.send(device.subscription, MESSAGE).outcome == "rejected"
        assert len(server.requests) == 1

    @pytest.mark.parametrize("p256dh", ["", "AAAA", "B" + "A" * 86])
    def test_기기_키로_암호화할_수_없으면_예외_없이_rejected다(self, server, sender, device, p256dh):
        assert sender.send(replace(device.subscription, p256dh=p256dh), MESSAGE) == SendResult("rejected")
        assert server.requests == []
