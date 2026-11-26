"""
약관 동의 서비스

회원과 게스트가 함께 쓴다. 키는 Kratos identity id(JWT sub)이고, 지금 동의해야 하는 버전(required_version)에
동의한 행이 있으면 동의한 것이다. 그 버전은 CONSENT_VERSION이고, 예고한 CONSENT_NEXT_VERSION이 시행되면
(CONSENT_NEXT_EFFECTIVE_AT 이후, CONSENT_NEXT_REQUIRES_RECONSENT일 때) 재배포 없이 그 버전으로 바뀐다. 버전마다 한 행을 남기고, 같은 버전에 다시 동의하면 처음 행을 그대로 둔다.
선택 동의인 사용성 분석(analytics)은 그 행에 두고, 같은 버전에 다시 동의하며 다른 값을 보내면 그 값과 시각만 바꾼다.

- 회원: 인증 의존성(app/core/auth/dependencies.py)과 GraphQL 컨텍스트의 428, PUT /v1/users/me/consent, 파기(app/domain/user/purge.py)
- 게스트: 생성(Kratos를 부르기 전에 버전을 확인하고, 동의를 게스트 행과 한 트랜잭션에 기록), 게스트 의존성의 428,
  PUT /v1/guests/me/consent, 폐기(게스트 행 삭제와 한 트랜잭션) (app/domain/guest)

다음 약관 예고(CONSENT_NEXT_*)는 앱이 기동할 때 consent_announcement에 기록한다(record_announcement, app/main.py).
회원이 예고를 확인하면 consent_notice_seen에 (sub, version, 예고 내용의 digest)마다 처음 확인한 시각을 남긴다
(PUT /v1/users/me/consent-notice). 같은 버전의 예고 내용이 바뀌면 프로필의 consent_notice.seen_at은 다시 null이다.

함수는 받은 세션에 쓰고 커밋하지 않는다.

테스트: tests/domain/consent/test_service.py, tests/domain/consent/test_required_version.py,
tests/domain/consent/test_announcement.py, tests/domain/consent/test_notice_seen.py
"""
import hashlib
import json
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

import app.core.config as app_config
from app.crud import consent as crud
from app.domain.consent.exceptions import ConsentNoticeVersionMismatchError, ConsentVersionMismatchError
from app.domain.consent.model import Consent, ConsentAnnouncement, ConsentNoticeSeen
from app.domain.consent.schema.dto import (
    ConsentAnnouncementCreate,
    ConsentCreate,
    ConsentNoticeRead,
    ConsentNoticeSeenCreate,
)
from app.models.base import utc_now_naive


def clock() -> datetime:
    """지금 시각 (UTC, 시간대 포함). 테스트가 바꿔 끼운다"""
    return datetime.now(timezone.utc)


def next_in_effect() -> bool:
    """예고한 다음 약관(CONSENT_NEXT_VERSION)의 시행 시각이 지났으면 True. 예고가 없으면 False"""
    effective_at = app_config.settings.CONSENT_NEXT_EFFECTIVE_AT
    return effective_at is not None and clock() >= effective_at


def required_version() -> str:
    """지금 동의해야 하는 약관 버전.

    다음 약관이 시행되었고 다시 동의를 받으면(CONSENT_NEXT_REQUIRES_RECONSENT) CONSENT_NEXT_VERSION, 아니면 CONSENT_VERSION
    """
    settings = app_config.settings
    if settings.CONSENT_NEXT_REQUIRES_RECONSENT and next_in_effect():
        return settings.CONSENT_NEXT_VERSION
    return settings.CONSENT_VERSION


def notice() -> ConsentNoticeRead | None:
    """예고한 다음 약관. 예고가 없으면 None. 시행 뒤에도 예고 설정을 지울 때까지 in_effect=True로 돌려준다.
    seen_at은 null이다 (회원의 확인 시각은 member_notice)"""
    settings = app_config.settings
    if settings.CONSENT_NEXT_VERSION is None:
        return None
    return ConsentNoticeRead(
        version=settings.CONSENT_NEXT_VERSION,
        effective_at=settings.CONSENT_NEXT_EFFECTIVE_AT.astimezone(timezone.utc),
        url=settings.CONSENT_NEXT_URL,
        requires_reconsent=settings.CONSENT_NEXT_REQUIRES_RECONSENT,
        message=settings.CONSENT_NEXT_MESSAGE,
        in_effect=next_in_effect(),
    )


def member_notice(session: Session, sub: str) -> ConsentNoticeRead | None:
    """notice()에 sub가 지금의 예고 내용을 처음 확인한 시각(seen_at)을 더한다"""
    result = notice()
    if result is None:
        return None
    data, digest = _announcement()
    seen = crud.get_notice_seen(session, sub, data.version, digest)
    result.seen_at = seen.first_seen_at if seen is not None else None
    return result


def _utc_naive(value: datetime) -> datetime:
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _announcement() -> tuple[ConsentAnnouncementCreate, str] | None:
    """예고 설정의 내용과 그 digest(SHA-256). 예고가 없으면 None"""
    settings = app_config.settings
    if settings.CONSENT_NEXT_VERSION is None:
        return None
    data = ConsentAnnouncementCreate(
        version=settings.CONSENT_NEXT_VERSION,
        effective_at=_utc_naive(settings.CONSENT_NEXT_EFFECTIVE_AT),
        url=settings.CONSENT_NEXT_URL,
        requires_reconsent=settings.CONSENT_NEXT_REQUIRES_RECONSENT,
        message=settings.CONSENT_NEXT_MESSAGE,
    )
    content = [data.version, data.effective_at.isoformat(), data.url, data.requires_reconsent, data.message]
    return data, hashlib.sha256(json.dumps(content, ensure_ascii=False).encode()).hexdigest()


def record_announcement(session: Session) -> ConsentAnnouncement | None:
    """예고한 다음 약관을 기록한다. 예고가 없으면 None.

    같은 내용의 행이 이미 있으면 그 행을 두고(first_announced_at을 바꾸지 않는다) 돌려준다. 내용이 바뀌면 새 행을 더한다.
    """
    announced = _announcement()
    if announced is None:
        return None
    data, digest = announced
    existing = crud.get_announcement(session, data.version, digest)
    if existing is not None:
        return existing

    # 앞서 쌓인 변경은 SAVEPOINT 밖에서 먼저 flush해, 그 변경의 IntegrityError를 여기서 삼키지 않는다
    session.flush()
    try:
        with session.begin_nested():
            return crud.create_announcement(session, ConsentAnnouncement.model_validate(
                data, update={"digest": digest, "first_announced_at": _utc_naive(clock())}
            ))
    except IntegrityError:
        # 같이 기동한 다른 인스턴스가 먼저 기록했다
        existing = crud.get_announcement(session, data.version, digest)
        if existing is None:
            raise
        return existing


def record_notice_seen(session: Session, sub: str, data: ConsentNoticeSeenCreate) -> ConsentNoticeSeen:
    """sub가 지금의 예고 내용을 확인한 기록을 남긴다. 예고한 버전이 아니면(예고가 없으면) ConsentNoticeVersionMismatchError.

    같은 내용을 이미 기록했으면 처음 행(first_seen_at)을 그대로 돌려준다.
    """
    announced = _announcement()
    if announced is None or data.version != announced[0].version:
        raise ConsentNoticeVersionMismatchError()
    digest = announced[1]
    existing = crud.get_notice_seen(session, sub, data.version, digest)
    if existing is not None:
        return existing

    # 앞서 쌓인 변경은 SAVEPOINT 밖에서 먼저 flush해, 그 변경의 IntegrityError를 여기서 삼키지 않는다
    session.flush()
    try:
        with session.begin_nested():
            return crud.create_notice_seen(session, ConsentNoticeSeen.model_validate(
                data, update={"sub": sub, "digest": digest, "first_seen_at": _utc_naive(clock())}
            ))
    except IntegrityError:
        # 같은 확인을 다른 요청이 먼저 기록했다
        existing = crud.get_notice_seen(session, sub, data.version, digest)
        if existing is None:
            raise
        return existing


def check_version(data: ConsentCreate) -> None:
    """지금 동의해야 하는 약관 버전이 아니면 ConsentVersionMismatchError"""
    if data.version != required_version():
        raise ConsentVersionMismatchError()


def current_consent(session: Session, sub: str) -> Consent | None:
    """sub가 지금 동의해야 하는 약관 버전에 동의한 행. 동의하지 않았으면 None"""
    return crud.get_consent(session, sub, required_version())


def consent_pending(session: Session, sub: str) -> bool:
    """sub가 현재 약관 버전에 동의하지 않았으면 True"""
    return current_consent(session, sub) is None


def record_consent(session: Session, sub: str, data: ConsentCreate) -> Consent:
    """sub의 동의를 기록한다. 현재 버전이 아니면 ConsentVersionMismatchError.

    이미 기록한 버전이면 처음 행(consented_at)을 두고, analytics를 보냈고 저장된 값과 다르면 analytics와
    analytics_updated_at만 바꾼다. analytics가 없거나(null) 같은 값이면 바꾸지 않는다.
    """
    check_version(data)
    existing = crud.get_consent(session, sub, data.version)
    if existing is not None:
        return _apply_analytics(session, existing, data)

    chosen_at = None if data.analytics is None else utc_now_naive()
    # 앞서 쌓인 변경은 SAVEPOINT 밖에서 먼저 flush해, 그 변경의 IntegrityError를 여기서 삼키지 않는다
    session.flush()
    try:
        with session.begin_nested():
            return crud.create_consent(
                session, Consent.model_validate(data, update={"sub": sub, "analytics_updated_at": chosen_at})
            )
    except IntegrityError:
        # 같은 동의를 다른 요청이 먼저 기록했다. 그 행에 이 요청의 analytics를 적용한다
        existing = crud.get_consent(session, sub, data.version)
        if existing is None:
            raise
        return _apply_analytics(session, existing, data)


def _apply_analytics(session: Session, consent: Consent, data: ConsentCreate) -> Consent:
    """이미 있는 동의 행에 보낸 analytics를 적용한다. 없거나(null) 저장된 값과 같으면 바꾸지 않는다"""
    if data.analytics is None:
        return consent
    return crud.set_analytics(session, consent, data.analytics, utc_now_naive())


def delete_consents(session: Session, subs: Iterable[str]) -> None:
    """subs의 동의 기록과 예고 확인 기록을 모두 지운다 (계정을 지울 때)"""
    crud.delete_consents(session, subs)
