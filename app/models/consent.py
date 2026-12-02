"""
Consent 모델

약관 동의 기록(Consent), 다음 약관 예고 기록(ConsentAnnouncement), 회원이 예고를 확인한 기록(ConsentNoticeSeen). 동의 항목(만 14세 이상, 이용약관, 개인정보처리방침)은 셋 모두 동의해야 기록되므로 따로 두지 않는다.
선택 동의인 사용성 분석(analytics)은 같은 행에 둔다.
키 sub는 Kratos identity id(JWT sub)이고 회원과 게스트가 함께 쓴다 (app/domain/consent).
"""
from pydantic import NaiveDatetime
from sqlmodel import Field, SQLModel

from app.models.base import utc_now_naive


class Consent(SQLModel, table=True):
    """약관 동의 ((sub, version)마다 한 행)"""
    __tablename__ = "consent"

    sub: str = Field(primary_key=True)
    version: str = Field(primary_key=True)  # 동의한 약관 시행일 (app/domain/consent/service.py required_version)
    consented_at: NaiveDatetime = Field(default_factory=utc_now_naive)  # 그 버전에 처음 동의한 시각(UTC)
    analytics: bool | None = Field(default=None, nullable=True)  # 사용성 분석 동의(선택). 고르지 않았으면 None
    analytics_updated_at: NaiveDatetime | None = Field(default=None, nullable=True)  # analytics를 마지막으로 정한 시각(UTC)


class ConsentAnnouncement(SQLModel, table=True):
    """다음 약관 예고 기록 ((version, digest)마다 한 행)

    앱이 CONSENT_NEXT_* 설정으로 처음 기동할 때 한 행을 넣는다. 같은 버전의 예고 내용(시행 시각·주소·재동의·안내)을
    바꾸면 digest가 달라 새 행이 더해지고, 이전 행은 그대로 남는다.
    """
    __tablename__ = "consent_announcement"

    version: str = Field(primary_key=True)  # 예고한 약관 버전 (CONSENT_NEXT_VERSION)
    digest: str = Field(primary_key=True)  # 예고 내용(version, effective_at, url, requires_reconsent, message)의 SHA-256
    effective_at: NaiveDatetime  # 시행 시각(UTC)
    url: str | None = Field(default=None, nullable=True)
    requires_reconsent: bool
    message: str | None = Field(default=None, nullable=True)
    first_announced_at: NaiveDatetime = Field(default_factory=utc_now_naive)  # 이 내용으로 처음 기동한 시각(UTC)


class ConsentNoticeSeen(SQLModel, table=True):
    """회원이 다음 약관 예고를 확인한 기록 ((sub, version, digest)마다 한 행, 처음 확인한 시각을 둔다)

    digest는 확인한 예고 내용의 ConsentAnnouncement.digest다. 같은 버전의 예고 내용이 바뀌면 다시 확인해야 하고,
    이전 내용을 확인한 행은 그대로 남는다.
    """
    __tablename__ = "consent_notice_seen"

    sub: str = Field(primary_key=True)
    version: str = Field(primary_key=True)  # 확인한 예고의 약관 버전 (CONSENT_NEXT_VERSION)
    digest: str = Field(primary_key=True)  # 확인한 예고 내용 (ConsentAnnouncement.digest)
    first_seen_at: NaiveDatetime = Field(default_factory=utc_now_naive)  # 처음 확인한 시각(UTC)
