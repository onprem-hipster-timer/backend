"""
Guest Domain DTO

이름과 비밀번호는 먼저 NFC로 정규화한다. 기기마다 같은 글자가 다른 유니코드 형태로 올 수 있다.
이름은 공백 문자(Python 공백, 유니코드 Zs)가 이어진 곳을 공백 하나(U+0020)로 바꾸고 앞뒤를 뗀 뒤 1~50자이고,
Cc·Cf·Cs·Co·Cn·Zl·Zp 범주의 문자는 받지 않는다. 같은 리소스 안에서 이름은 겹치지 않는다
(정규화한 이름이 정확히 같으면 같은 이름).
비밀번호는 생성 때 4자(코드 포인트) 이상이고 공백 문자만으로 되어 있지 않으며 UTF-8로 72바이트 이하(bcrypt 한도)면 받는다.
앞뒤 공백을 떼지 않고, 다른 규칙은 없다.
"""
import unicodedata
from uuid import UUID

from pydantic import field_validator

from app.core.base_model import CustomModel
from app.domain.consent.schema.dto import ConsentNoticeRead
from app.models.visibility import ResourceType

GUEST_NAME_MAX_LENGTH = 50
GUEST_PASSWORD_MIN_LENGTH = 4
GUEST_PASSWORD_MAX_BYTES = 72


# 이름에 쓸 수 없는 유니코드 범주 (제어, 서식, 서로게이트, 사용자 정의, 미지정, 줄·문단 구분)
REFUSED_NAME_CATEGORIES = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


def _is_space(ch: str) -> bool:
    """이름과 비밀번호 규칙이 보는 공백 문자 (Python 공백, 유니코드 Zs)"""
    return ch.isspace() or unicodedata.category(ch) == "Zs"


def normalize_guest_name(value: str) -> str:
    """이름의 정규형: NFC, 이어진 공백 문자는 공백 하나, 앞뒤 공백 없음. 규칙에 맞지 않으면 ValueError"""
    name = unicodedata.normalize("NFC", value)
    name = " ".join("".join(" " if _is_space(ch) else ch for ch in name).split())
    if any(unicodedata.category(ch) in REFUSED_NAME_CATEGORIES for ch in name):
        raise ValueError("이름에 쓸 수 없는 문자가 있습니다")
    if not 1 <= len(name) <= GUEST_NAME_MAX_LENGTH:
        raise ValueError(f"이름은 1~{GUEST_NAME_MAX_LENGTH}자여야 합니다")
    return name


class GuestLookup(CustomModel):
    """게스트 이름 찾기 요청"""
    resource_type: ResourceType
    resource_id: UUID
    name: str

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return normalize_guest_name(v)


class GuestLookupRead(CustomModel):
    """게스트 이름 찾기 응답. 그 이름의 게스트가 없으면 handle은 null"""
    handle: str | None


class GuestCreate(GuestLookup):
    """게스트 생성 요청"""
    password: str

    @field_validator("password")
    @classmethod
    def validate_password(cls, v: str) -> str:
        v = unicodedata.normalize("NFC", v)
        if not v:
            raise ValueError("비밀번호를 입력하세요")
        if len(v) < GUEST_PASSWORD_MIN_LENGTH:
            raise ValueError(f"비밀번호는 {GUEST_PASSWORD_MIN_LENGTH}자 이상이어야 합니다")
        if all(_is_space(ch) for ch in v):
            raise ValueError("비밀번호에는 공백이 아닌 문자가 있어야 합니다")
        if len(v.encode("utf-8")) > GUEST_PASSWORD_MAX_BYTES:
            raise ValueError(f"비밀번호는 {GUEST_PASSWORD_MAX_BYTES}바이트 이하여야 합니다")
        return v


class GuestRead(CustomModel):
    """게스트 생성 응답. 클라이언트는 handle과 비밀번호로 Kratos에 로그인한다"""
    guest_id: UUID
    handle: str
    resource_type: ResourceType
    resource_id: UUID


class GuestConsentRead(CustomModel):
    """게스트의 약관 동의 상태 (GET /v1/guests/me/consent). 필드는 회원 프로필(MyProfileRead)과 같은 뜻이다"""
    consent_version: str  # 지금 동의해야 하는 약관 버전. 동의할 때 그대로 보낸다
    consent_required: bool  # consent_version에 동의하지 않았으면 True
    consent_notice: ConsentNoticeRead | None = None  # 예고한 다음 약관(seen_at은 null). 예고가 없으면 null
