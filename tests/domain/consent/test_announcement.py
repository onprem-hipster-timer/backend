"""다음 약관 예고 기록 (app/domain/consent/service.py record_announcement, app/main.py record_consent_announcement)

앱이 CONSENT_NEXT_* 설정으로 기동할 때 consent_announcement에 한 행을 남긴다. 같은 내용으로 다시 기동하면 처음 행을
그대로 두고, 같은 버전의 내용(시행 시각·주소·재동의·안내)이 바뀌면 행을 더한다.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import insert
from sqlmodel import SQLModel, Session, select

import app.core.config as app_config
from app.domain.consent import service
from app.models.consent import ConsentAnnouncement

NEXT = "2027-01-01"
EFFECTIVE_AT = datetime(2027, 1, 1, 0, 0, tzinfo=timezone(timedelta(hours=9)))
STARTED = datetime(2026, 11, 27, 3, 0, tzinfo=timezone.utc)


@pytest.fixture
def app_db(test_engine):
    """record_consent_announcement가 여는 세션을 테스트 엔진으로 바꾼다"""
    from app.db.session import _session_manager

    original = _session_manager.engine
    _session_manager.engine = test_engine
    SQLModel.metadata.create_all(test_engine)
    try:
        yield test_engine
    finally:
        _session_manager.engine = original


@pytest.fixture
def announce(monkeypatch):
    def apply(**values):
        settings = {"CONSENT_NEXT_VERSION": NEXT, "CONSENT_NEXT_EFFECTIVE_AT": EFFECTIVE_AT,
                    "CONSENT_NEXT_URL": None, "CONSENT_NEXT_REQUIRES_RECONSENT": True, "CONSENT_NEXT_MESSAGE": None,
                    **values}
        for name, value in settings.items():
            monkeypatch.setattr(app_config.settings, name, value)
    return apply


@pytest.fixture
def at(monkeypatch):
    def apply(when: datetime):
        monkeypatch.setattr(service, "clock", lambda: when)
    apply(STARTED)
    return apply


def _start():
    from app.main import record_consent_announcement
    record_consent_announcement()


def _rows(engine) -> list[ConsentAnnouncement]:
    with Session(engine) as session:
        rows = session.exec(select(ConsentAnnouncement).order_by(ConsentAnnouncement.first_announced_at)).all()
        for row in rows:
            session.expunge(row)
        return list(rows)


def test_예고가_없으면_기동해도_아무것도_기록하지_않는다(app_db, at):
    assert app_config.settings.CONSENT_NEXT_VERSION is None
    _start()
    assert _rows(app_db) == []


def test_예고하고_기동하면_예고_내용과_기동_시각을_UTC로_한_행_기록한다(app_db, announce, at):
    announce(CONSENT_NEXT_URL="https://example.com/terms", CONSENT_NEXT_REQUIRES_RECONSENT=False,
             CONSENT_NEXT_MESSAGE="보관 기간이 바뀝니다.")
    _start()

    [row] = _rows(app_db)
    assert (row.version, row.effective_at, row.url, row.requires_reconsent, row.message, row.first_announced_at) == (
        NEXT, datetime(2026, 12, 31, 15, 0), "https://example.com/terms", False, "보관 기간이 바뀝니다.",
        datetime(2026, 11, 27, 3, 0),
    )
    assert len(row.digest) == 64


def test_같은_예고로_여러_번_기동해도_처음_기록_한_행만_남는다(app_db, announce, at):
    announce()
    _start()
    at(STARTED + timedelta(days=1))
    _start()
    at(EFFECTIVE_AT + timedelta(days=1))  # 시행 뒤 재기동
    _start()

    [row] = _rows(app_db)
    assert row.first_announced_at == datetime(2026, 11, 27, 3, 0)


def test_시행_뒤에_처음_기동해도_기록한다(app_db, announce, at):
    announce()
    at(EFFECTIVE_AT + timedelta(days=1))
    _start()
    [row] = _rows(app_db)
    assert row.first_announced_at == datetime(2027, 1, 1, 15, 0)


def test_시간대만_다르고_같은_순간이면_같은_예고로_본다(app_db, announce, at):
    announce()
    _start()
    announce(CONSENT_NEXT_EFFECTIVE_AT=datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc))
    _start()
    assert len(_rows(app_db)) == 1


@pytest.mark.parametrize("change", [
    {"CONSENT_NEXT_EFFECTIVE_AT": EFFECTIVE_AT + timedelta(days=7)},
    {"CONSENT_NEXT_URL": "https://example.com/terms/v2"},
    {"CONSENT_NEXT_REQUIRES_RECONSENT": False},
    {"CONSENT_NEXT_MESSAGE": "시행일이 바뀌었습니다."},
], ids=["시행_시각", "주소", "재동의", "안내"])
def test_같은_버전의_예고_내용을_바꾸면_이전_행을_두고_새_행을_더한다(app_db, announce, at, change):
    announce()
    _start()
    announce(**change)
    at(STARTED + timedelta(days=2))
    _start()

    first, second = _rows(app_db)
    assert first.first_announced_at == datetime(2026, 11, 27, 3, 0)
    assert first.effective_at == datetime(2026, 12, 31, 15, 0)
    assert first.url is None and first.requires_reconsent is True and first.message is None
    assert second.first_announced_at == datetime(2026, 11, 29, 3, 0)
    assert (second.version, second.digest != first.digest) == (NEXT, True)


def test_이전_내용으로_되돌리면_그_내용의_처음_행을_그대로_둔다(app_db, announce, at):
    announce()
    _start()
    at(STARTED + timedelta(days=1))
    announce(CONSENT_NEXT_URL="https://example.com/terms/v2")
    _start()
    at(STARTED + timedelta(days=2))
    announce()
    _start()

    assert [row.first_announced_at for row in _rows(app_db)] == [
        datetime(2026, 11, 27, 3, 0), datetime(2026, 11, 28, 3, 0),
    ]


def test_다른_인스턴스가_먼저_기록했으면_그_행을_두고_실패하지_않는다(test_session, announce, at, monkeypatch):
    """조회와 삽입 사이에 다른 인스턴스가 같은 행을 커밋한 경우"""
    from app.crud import consent as crud

    announce()
    expected = service.record_announcement(test_session)
    test_session.flush()
    digest, earlier = expected.digest, datetime(2026, 11, 1)
    test_session.delete(expected)
    test_session.flush()
    test_session.execute(insert(ConsentAnnouncement).values(
        version=NEXT, digest=digest, effective_at=datetime(2026, 12, 31, 15, 0), requires_reconsent=True,
        first_announced_at=earlier,
    ))
    test_session.expire_all()
    real, calls = crud.get_announcement, []

    def not_seen_yet(session, version, digest):
        calls.append(version)
        return None if len(calls) == 1 else real(session, version, digest)

    monkeypatch.setattr(crud, "get_announcement", not_seen_yet)
    at(STARTED + timedelta(days=1))

    row = service.record_announcement(test_session)

    assert row.first_announced_at == earlier
    assert len(test_session.exec(select(ConsentAnnouncement)).all()) == 1
