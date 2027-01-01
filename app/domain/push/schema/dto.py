"""
Push Domain DTO
"""
from typing import Literal
from zoneinfo import ZoneInfo

from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid.utils import b64urldecode
from pydantic import Field, field_validator

from app.core.base_model import CustomModel
from app.webpush.endpoint import is_allowed_endpoint

# PostgreSQL의 unique 인덱스에 들어가는 길이
ENDPOINT_MAX_LENGTH = 2048
BASE64URL = r"^[A-Za-z0-9_-]+={0,2}$"


class PushConfigRead(CustomModel):
    """브라우저가 구독할 때 쓰는 설정"""
    enabled: bool
    vapid_public_key: str | None  # 꺼져 있으면 null


class PushSubscriptionKeys(CustomModel):
    """브라우저의 PushSubscription.toJSON()이 주는 keys"""
    p256dh: str = Field(pattern=BASE64URL, max_length=100)  # P-256 공개 키 (65바이트)
    auth: str = Field(pattern=BASE64URL, max_length=100)  # 인증 비밀 (16바이트)

    @field_validator("p256dh")
    @classmethod
    def validate_p256dh(cls, v: str) -> str:
        key = b64urldecode(v.encode())
        if len(key) != 65:
            raise ValueError("p256dh must be an uncompressed P-256 public key")
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), key)
        return v

    @field_validator("auth")
    @classmethod
    def validate_auth(cls, v: str) -> str:
        if len(b64urldecode(v.encode())) != 16:
            raise ValueError("auth must be 16 bytes")
        return v


class PushSubscriptionUpsert(CustomModel):
    """구독 등록 (PUT /v1/push/subscriptions의 본문)"""
    endpoint: str = Field(max_length=ENDPOINT_MAX_LENGTH)  # 허용한 푸시 서버의 https 주소
    keys: PushSubscriptionKeys
    locale: str = Field(pattern=r"^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$", max_length=35)  # 언어 태그 (예: ko-KR)
    timezone: ZoneInfo  # IANA 시간대 (예: Asia/Seoul)

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, v: str) -> str:
        if not v.isascii() or not is_allowed_endpoint(v):
            raise ValueError("endpoint must be an https URL of an allowed push service")
        return v


class PushSubscriptionDelete(CustomModel):
    """구독 삭제 (DELETE /v1/push/subscriptions의 본문)"""
    endpoint: str


class PushTestResult(CustomModel):
    """구독 하나의 시험 전송 결과"""
    outcome: Literal["ok", "gone", "retry", "rejected"]  # app/webpush/sender.py SendResult
    status: int | None  # 푸시 서버의 응답 상태. 요청하지 않았거나 닿지 못했으면 null


class PushTestRead(CustomModel):
    """시험 전송 결과 (구독마다 하나)"""
    results: list[PushTestResult]
