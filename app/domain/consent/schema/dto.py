"""
Consent Domain DTO
"""
from datetime import datetime
from typing import Literal

from pydantic import NaiveDatetime, StrictBool

from app.core.base_model import CustomModel


class ConsentCreate(CustomModel):
    """약관 동의 — 세 항목 모두 true여야 한다. 사용성 분석(analytics)은 선택이다

    PUT /v1/users/me/consent·PUT /v1/guests/me/consent의 본문이고 POST /v1/guests의 consent다.
    """
    version: str  # 동의한 약관 시행일. 지금 동의해야 하는 버전(프로필의 consent_version)과 같아야 한다
    age_over_14: Literal[True]
    terms: Literal[True]
    privacy: Literal[True]
    analytics: StrictBool | None = None  # 사용성 분석 동의. 빠졌거나 null이면 고르지 않음(저장된 값을 두고 바꾸지 않는다)


class ConsentNoticeRead(CustomModel):
    """예고한 다음 약관 (CONSENT_NEXT_*). 예고가 없으면 응답의 consent_notice는 null이다"""
    version: str  # CONSENT_NEXT_VERSION
    effective_at: datetime  # 시행 시각 (UTC)
    url: str | None  # 바뀐 문서 주소
    requires_reconsent: bool  # 시행 뒤 이 버전에 다시 동의해야 하면 True
    message: str | None  # 운영자가 쓴 안내 문구
    in_effect: bool  # 시행 시각이 지났으면 True
    seen_at: datetime | None = None  # 회원이 지금의 예고 내용을 처음 확인한 시각 (UTC). 확인하지 않았거나 게스트면 null


class ConsentAnnouncementCreate(CustomModel):
    """다음 약관 예고 기록 (CONSENT_NEXT_*에서 만든다)"""
    version: str
    effective_at: NaiveDatetime  # 시행 시각(UTC)
    url: str | None
    requires_reconsent: bool
    message: str | None


class ConsentNoticeSeenCreate(CustomModel):
    """예고 확인 (PUT /v1/users/me/consent-notice의 본문)"""
    version: str  # 확인한 예고의 버전. 프로필의 consent_notice.version과 같아야 한다
