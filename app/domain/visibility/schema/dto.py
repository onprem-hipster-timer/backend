"""
Visibility Domain DTO (Data Transfer Objects)

접근권한 관련 데이터 전송 객체
"""
from datetime import datetime
from typing import Optional, List
from uuid import UUID

from pydantic import ConfigDict, field_validator, model_validator

from app.core.base_model import CustomModel
from app.models.visibility import VisibilityLevel, ResourceType


def _normalize_email_entries(values: Optional[List[str]]) -> Optional[List[str]]:
    """이메일·도메인은 대소문자를 구분하지 않으므로 앞뒤 공백을 지우고 소문자로 바꾼 뒤 중복을 없앤다."""
    if values is None:
        return None
    return list(dict.fromkeys(value.strip().lower() for value in values))


class VisibilityUpdate(CustomModel):
    """접근권한 설정 업데이트 DTO"""
    level: VisibilityLevel
    allowed_user_ids: Optional[List[str]] = None  # SELECTED_FRIENDS 레벨에서만 사용
    allowed_emails: Optional[List[str]] = None  # ALLOWED_EMAILS 레벨에서만 사용
    allowed_domains: Optional[List[str]] = None  # ALLOWED_EMAILS 레벨에서만 사용

    _normalize_email_entries = field_validator("allowed_emails", "allowed_domains")(_normalize_email_entries)


class VisibilityPatch(CustomModel):
    """접근권한 부분 변경 DTO. 준 필드만 바꾼다 (VisibilityService.patch_visibility)

    add_*·remove_*는 지금 목록에 더하고 뺀다. 같은 항목을 둘 다에 주면 422다. 레벨이 바뀌면 이전 레벨의 목록은 지우고 빈 목록에서 시작한다.
    user_ids는 SELECTED_FRIENDS에서, emails·domains는 ALLOWED_EMAILS에서만 쓴다.
    """
    level: Optional[VisibilityLevel] = None
    add_user_ids: Optional[List[str]] = None
    remove_user_ids: Optional[List[str]] = None
    add_emails: Optional[List[str]] = None
    remove_emails: Optional[List[str]] = None
    add_domains: Optional[List[str]] = None
    remove_domains: Optional[List[str]] = None

    _normalize_email_entries = field_validator(
        "add_emails", "remove_emails", "add_domains", "remove_domains",
    )(_normalize_email_entries)

    @model_validator(mode="after")
    def _require_change(self):
        """바꿀 필드가 하나도 없으면 거절한다"""
        if all(value is None for value in self.model_dump().values()):
            raise ValueError("at least one field must be given")
        return self

    @model_validator(mode="after")
    def _reject_add_and_remove_of_same_entry(self):
        """같은 항목을 add_*와 remove_*에 함께 주면 레벨과 상관없이 거절한다. 이메일·도메인은 정규화한 뒤 비교한다"""
        for name in ("user_ids", "emails", "domains"):
            removed = set(getattr(self, f"remove_{name}") or [])
            both = [value for value in getattr(self, f"add_{name}") or [] if value in removed]
            if both:
                raise ValueError(f"add_{name} and remove_{name} both contain {', '.join(both)}")
        return self


class VisibilityRead(CustomModel):
    """접근권한 설정 조회 DTO"""
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    resource_type: ResourceType
    resource_id: UUID
    owner_id: str
    level: VisibilityLevel
    allowed_user_ids: List[str] = []  # AllowList에서 조회
    allowed_emails: List[str] = []  # 이메일 허용 목록에서 조회
    allowed_domains: List[str] = []  # 도메인 허용 목록에서 조회
    created_at: datetime
    updated_at: datetime


class ResourceWithVisibility(CustomModel):
    """접근권한이 포함된 리소스 정보"""
    resource_id: UUID
    resource_type: ResourceType
    owner_id: str
    visibility_level: VisibilityLevel = VisibilityLevel.PRIVATE
    is_shared_with_me: bool = False  # 다른 사용자에게 공유된 것인지
