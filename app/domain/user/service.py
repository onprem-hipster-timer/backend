"""
UserProfile Service

JIT(Just-In-Time) 프로필 동기화 및 친추 식별자(코드/이메일) 해석.

식별자 전략:
- friend_code = secrets.token_urlsafe(32) — 외부 공유용 무작위 코드. OIDC sub에서
  파생하지 않고 DB에 저장해 안정성을 유지한다.
- verified_email = normalize(email) — email_verified == true일 때만 저장한다.
  친구 추가 매칭용으로만 사용하고 API 응답/검색/목록에는 노출하지 않는다.

provider-agnostic 원칙: 출처는 이미 검증된 access token의 표준 OIDC 클레임뿐
(UserInfo·Admin API·provider SDK 호출 없음).
"""
import logging
import secrets
from datetime import datetime, timedelta
from enum import Enum

from sqlmodel import Session

import app.core.config as app_config
from app.core.auth import CurrentUser
from app.crud import user_profile as crud
from app.domain.consent import service as consent_service
from app.domain.consent.schema.dto import ConsentCreate, ConsentNoticeSeenCreate
from app.domain.user.exceptions import AccountDeletedError
from app.domain.user.model import UserProfile
from app.models.base import utc_now_naive

logger = logging.getLogger(__name__)


def generate_friend_code() -> str:
    """외부 공유용 URL-safe 무작위 친구코드 생성."""
    return secrets.token_urlsafe(32)


def verified_email_for(email: str) -> str:
    """친구 추가 매칭용 검증 이메일 정규화."""
    return email.strip().lower()


def _display_name_from_claims(current_user: CurrentUser) -> str | None:
    """표시명 폴백: name → preferred_username → None (email local-part는 미사용)."""
    if current_user.name:
        return current_user.name
    claims = current_user.raw_claims or {}
    return claims.get("preferred_username") or None


def _verified_email_from_claims(current_user: CurrentUser) -> str | None:
    """검증된(email_verified) 이메일이 있을 때만 verified_email 반환, 아니면 None."""
    if current_user.email and current_user.email_verified:
        return verified_email_for(current_user.email)
    return None


class AccountState(str, Enum):
    ACTIVE = "active"
    DORMANT = "dormant"  # 탈퇴 신청 후 파기 전
    DELETED = "deleted"  # 파기됨


def account_state(session: Session, sub: str) -> AccountState:
    """sub의 계정 상태. 프로필이 아직 없으면 ACTIVE."""
    if crud.is_purged(session, sub):
        return AccountState.DELETED
    profile = crud.get_by_sub(session, sub)
    if profile is not None and profile.deletion_requested_at is not None:
        return AccountState.DORMANT
    return AccountState.ACTIVE


def deletion_scheduled_at(profile: UserProfile) -> datetime | None:
    """이 시각이 지난 뒤의 첫 파기 실행이 계정을 지운다"""
    if profile.deletion_requested_at is None:
        return None
    return profile.deletion_requested_at + timedelta(days=app_config.settings.ACCOUNT_DELETION_GRACE_DAYS)


class UserProfileService:
    """사용자 표시 프로필 비즈니스 로직"""

    def __init__(self, session: Session, current_user: CurrentUser):
        self.session = session
        self.current_user = current_user

    def sync_from_current_user(self) -> UserProfile:
        """
        현재 인증된 사용자의 표준 OIDC 클레임으로 프로필을 upsert.

        write 증폭 방지: PK 조회 후 **신규이거나 값이 바뀐 경우에만** 기록.
        (전역 in-memory 상태 없이 idempotent — 테스트 격리 안전)
        """
        cu = self.current_user
        claims = cu.raw_claims or {}
        iss = claims.get("iss")
        display_name = _display_name_from_claims(cu)
        avatar_url = cu.picture
        verified_email = _verified_email_from_claims(cu)

        profile = crud.get_by_sub(self.session, cu.sub)
        if profile is None:
            profile = crud.create_profile(
                self.session,
                crud.UserProfileSyncData(
                    sub=cu.sub,
                    iss=iss,
                    display_name=display_name,
                    avatar_url=avatar_url,
                    friend_code=self._new_unique_friend_code(),
                    verified_email=verified_email,
                ),
            )
            logger.info(
                "Created user profile sub=%s (name=%s, picture=%s, email_indexed=%s)",
                cu.sub, display_name is not None, avatar_url is not None, verified_email is not None,
            )
            return profile

        # 변경 필드만 기록(write 증폭 방지)은 crud에 위임. 서비스는 "어떤 값을 동기화할지"만
        # 판단한다: iss는 클레임에 없으면 기존값 유지, friend_code는 비어있을 때만 무작위 백필.
        crud.update_profile_if_changed(
            self.session,
            profile,
            crud.UserProfileSyncData(
                sub=cu.sub,
                iss=iss or profile.iss,
                display_name=display_name,
                avatar_url=avatar_url,
                friend_code=profile.friend_code or self._new_unique_friend_code(),
                verified_email=verified_email,
            ),
        )
        return profile

    def record_consent(self, data: ConsentCreate) -> UserProfile:
        """현재 약관 버전에 대한 동의를 기록. 다른 버전이면 ConsentVersionMismatchError, 파기한 계정이면
        AccountDeletedError. 커밋할 때까지 프로필 행을 잠근다(파기는 그동안 기다린다)."""
        crud.get_by_sub(self.session, self.current_user.sub, for_update=True)
        if account_state(self.session, self.current_user.sub) == AccountState.DELETED:
            raise AccountDeletedError()
        consent_service.record_consent(self.session, self.current_user.sub, data)
        return self.sync_from_current_user()

    def record_notice_seen(self, data: ConsentNoticeSeenCreate) -> None:
        """다음 약관 예고를 확인한 기록. 예고한 버전이 아니면 ConsentNoticeVersionMismatchError, 파기한 계정이면
        AccountDeletedError. 커밋할 때까지 프로필 행을 잠근다(파기는 그동안 기다린다)."""
        crud.get_by_sub(self.session, self.current_user.sub, for_update=True)
        if account_state(self.session, self.current_user.sub) == AccountState.DELETED:
            raise AccountDeletedError()
        consent_service.record_notice_seen(self.session, self.current_user.sub, data)

    def request_deletion(self) -> tuple[UserProfile, bool]:
        """탈퇴 신청(휴면). 이미 신청했으면 처음 시각을 유지한다. 새로 신청했으면 True."""
        profile = self.sync_from_current_user()
        if profile.deletion_requested_at is not None:
            return profile, False
        return crud.set_deletion_requested_at(self.session, profile, utc_now_naive()), True

    def cancel_deletion(self) -> tuple[UserProfile, bool]:
        """탈퇴 신청 취소. 신청 상태였으면 True."""
        profile = self.sync_from_current_user()
        if profile.deletion_requested_at is None:
            return profile, False
        return crud.set_deletion_requested_at(self.session, profile, None), True

    def _new_unique_friend_code(self) -> str:
        """충돌 가능성은 극히 낮지만 DB 조회로 방어한다."""
        while True:
            friend_code = generate_friend_code()
            if crud.get_by_friend_code(self.session, friend_code) is None:
                return friend_code

    def resolve_friend_code(self, friend_code: str) -> str | None:
        """친구코드 → sub 해석 (직접 매칭). 없거나 휴면 계정이면 None."""
        profile = crud.get_by_friend_code(self.session, friend_code)
        return profile.sub if profile and profile.deletion_requested_at is None else None

    def resolve_email(self, email: str) -> str | None:
        """이메일 → sub 해석. 저장된 검증 이메일만 매칭. 없거나 휴면 계정이면 None."""
        if not email:
            return None
        profile = crud.get_by_verified_email(self.session, verified_email_for(email))
        return profile.sub if profile and profile.deletion_requested_at is None else None
