"""
Consent 모델

약관 동의 기록. 동의 항목(만 14세 이상, 이용약관, 개인정보처리방침)은 셋 모두 동의해야 기록되므로 따로 두지 않는다.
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
