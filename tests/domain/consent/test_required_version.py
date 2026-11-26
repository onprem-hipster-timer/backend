"""지금 동의해야 하는 약관 버전 (app/domain/consent/service.py required_version)

예고(CONSENT_NEXT_*)가 없으면 CONSENT_VERSION이다. 예고한 버전은 시행 시각(CONSENT_NEXT_EFFECTIVE_AT)부터, 다시 동의를
받을 때(CONSENT_NEXT_REQUIRES_RECONSENT)만 동의할 버전이 된다. 시각은 service.clock을 바꿔 끼운다.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.core.config as app_config
from app.domain.consent import service
from app.domain.consent.exceptions import ConsentVersionMismatchError
from app.domain.consent.schema.dto import ConsentCreate

CURRENT = "2026-11-19"
NEXT = "2027-01-01"
EFFECTIVE_AT = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)  # 2027-01-01 00:00 KST


@pytest.fixture
def announce(monkeypatch):
    def apply(requires_reconsent: bool = True, effective_at: datetime = EFFECTIVE_AT):
        monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", CURRENT)
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", NEXT)
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", effective_at)
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_REQUIRES_RECONSENT", requires_reconsent)
    return apply


@pytest.fixture
def at(monkeypatch):
    def apply(when: datetime):
        monkeypatch.setattr(service, "clock", lambda: when)
    return apply


def _consent(version: str) -> ConsentCreate:
    return ConsentCreate(version=version, age_over_14=True, terms=True, privacy=True)


def test_예고가_없으면_어느_시각이든_CONSENT_VERSION에_동의한다(at, monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", CURRENT)
    for when in (datetime(2000, 1, 1, tzinfo=timezone.utc), datetime(2999, 1, 1, tzinfo=timezone.utc)):
        at(when)
        assert service.required_version() == CURRENT
        assert service.next_in_effect() is False


def test_시행_전에는_이전_버전에_동의하고_예고한_버전은_거절한다(announce, at):
    announce()
    at(EFFECTIVE_AT - timedelta(microseconds=1))

    assert service.required_version() == CURRENT
    assert service.next_in_effect() is False
    service.check_version(_consent(CURRENT))
    with pytest.raises(ConsentVersionMismatchError):
        service.check_version(_consent(NEXT))


@pytest.mark.parametrize("after", [timedelta(0), timedelta(microseconds=1), timedelta(days=400)])
def test_시행_시각부터는_예고한_버전에_동의하고_이전_버전은_거절한다(announce, at, after):
    announce()
    at(EFFECTIVE_AT + after)

    assert service.required_version() == NEXT
    assert service.next_in_effect() is True
    service.check_version(_consent(NEXT))
    with pytest.raises(ConsentVersionMismatchError):
        service.check_version(_consent(CURRENT))


def test_시행_시각은_시간대가_달라도_같은_순간으로_비교한다(announce, at):
    kst = timezone(timedelta(hours=9))
    announce(effective_at=datetime(2027, 1, 1, 0, 0, tzinfo=kst))

    at(datetime(2026, 12, 31, 14, 59, 59, tzinfo=timezone.utc))
    assert service.required_version() == CURRENT
    at(datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc))
    assert service.required_version() == NEXT


def test_다시_동의를_받지_않는_변경은_시행_뒤에도_이전_버전에_동의한다(announce, at):
    announce(requires_reconsent=False)
    at(EFFECTIVE_AT + timedelta(days=1))

    assert service.next_in_effect() is True
    assert service.required_version() == CURRENT
    service.check_version(_consent(CURRENT))
    with pytest.raises(ConsentVersionMismatchError):
        service.check_version(_consent(NEXT))


def test_시행_뒤에는_이전_버전에만_동의한_사용자가_다시_동의할_때까지_대기한다(test_session, announce, at):
    announce()
    at(EFFECTIVE_AT - timedelta(days=1))
    service.record_consent(test_session, "a", _consent(CURRENT))
    assert service.consent_pending(test_session, "a") is False

    at(EFFECTIVE_AT)
    assert service.consent_pending(test_session, "a") is True
    assert service.current_consent(test_session, "a") is None

    service.record_consent(test_session, "a", _consent(NEXT))
    assert service.consent_pending(test_session, "a") is False
    assert service.current_consent(test_session, "a").version == NEXT


def test_운영자가_예고한_버전을_CONSENT_VERSION으로_올리고_예고를_지우면_결과가_같다(test_session, announce, at, monkeypatch):
    announce()
    at(EFFECTIVE_AT - timedelta(days=1))
    service.record_consent(test_session, "b", _consent(CURRENT))
    at(EFFECTIVE_AT + timedelta(days=1))
    service.record_consent(test_session, "a", _consent(NEXT))
    before = (service.required_version(), service.consent_pending(test_session, "a"),
              service.consent_pending(test_session, "b"))

    monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", NEXT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", None)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", None)
    after = (service.required_version(), service.consent_pending(test_session, "a"),
             service.consent_pending(test_session, "b"))

    assert before == after == (NEXT, False, True)
