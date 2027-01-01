"""
PushSubscription 모델

브라우저가 만든 Web Push 구독. 기기(브라우저 프로필)마다 한 행이고, 소유자에게 보내는 알림은 그 소유자의 모든 행으로 간다.
"""
from pydantic import NaiveDatetime
from sqlmodel import Field

from app.models.base import TimestampMixin, UUIDBase, utc_now_naive


class PushSubscription(UUIDBase, TimestampMixin, table=True):
    """Web Push 구독 (endpoint마다 한 행)"""
    __tablename__ = "push_subscription"

    owner_id: str = Field(index=True)  # 소유자 (OIDC sub claim)
    endpoint: str = Field(unique=True, index=True)  # 푸시 서버가 준 주소
    p256dh: str  # 본문 암호화에 쓰는 기기의 공개 키 (URL-safe Base64)
    auth: str  # 본문 암호화에 쓰는 기기의 인증 비밀 (URL-safe Base64)
    vapid_key_id: str  # 등록할 때의 VAPID_PUBLIC_KEY 식별값 (app/domain/push/service.py vapid_key_id)
    locale: str  # 문구 언어 (예: ko-KR)
    timezone: str  # IANA 시간대 (예: Asia/Seoul)
    user_agent: str | None = Field(default=None, nullable=True)  # 기기 구분 표시용
    last_seen_at: NaiveDatetime = Field(default_factory=utc_now_naive)  # 앱이 마지막으로 등록한 시각(UTC)
    last_success_at: NaiveDatetime | None = Field(default=None, nullable=True)  # 푸시 서버가 마지막으로 접수한 시각(UTC)
    failure_count: int = Field(default=0)  # 마지막 성공 뒤 이어진 거절 횟수
    first_failure_at: NaiveDatetime | None = Field(default=None, nullable=True)  # 이어진 거절의 첫 시각(UTC)
