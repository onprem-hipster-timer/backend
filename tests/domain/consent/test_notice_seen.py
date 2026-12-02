"""회원이 다음 약관 예고를 확인한 기록 (PUT /v1/users/me/consent-notice, service.record_notice_seen)

(sub, version, 예고 내용의 digest)마다 한 행이고 처음 확인한 시각을 둔다. 예고한 버전(CONSENT_NEXT_VERSION)만 받는다.
프로필의 consent_notice.seen_at은 지금의 예고 내용을 확인한 시각이고, 같은 버전의 내용이 바뀌면 다시 null이다.
"""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, insert
from sqlmodel import select

import app.core.config as app_config
from app.domain.consent import service
from app.domain.consent.schema.dto import ConsentNoticeSeenCreate
from app.models.consent import ConsentNoticeSeen

CURRENT = "2026-11-19"
NEXT = "2027-01-01"
EFFECTIVE_AT = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
SEEN_AT = datetime(2026, 12, 1, 9, 30, tzinfo=timezone.utc)
PATH = "/v1/users/me/consent-notice"


@pytest.fixture
def announced(monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", CURRENT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", NEXT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT)


@pytest.fixture
def at(monkeypatch):
    def apply(when: datetime):
        monkeypatch.setattr(service, "clock", lambda: when)
    apply(SEEN_AT)
    return apply


def _seen(version: str = NEXT) -> ConsentNoticeSeenCreate:
    return ConsentNoticeSeenCreate(version=version)


def _rows(session) -> set[tuple[str, str, datetime]]:
    return {(r.sub, r.version, r.first_seen_at) for r in session.exec(select(ConsentNoticeSeen)).all()}


def _digests(session) -> list[str]:
    return [r.digest for r in session.exec(select(ConsentNoticeSeen).order_by(ConsentNoticeSeen.first_seen_at)).all()]


# ============ 서비스 ============

def test_예고한_버전을_확인하면_처음_확인한_시각을_UTC로_기록한다(test_session, announced, at):
    service.record_notice_seen(test_session, "a", _seen())
    assert _rows(test_session) == {("a", NEXT, datetime(2026, 12, 1, 9, 30))}


def test_다시_확인해도_처음_확인한_시각을_그대로_둔다(test_session, announced, at):
    service.record_notice_seen(test_session, "a", _seen())
    at(SEEN_AT + timedelta(days=3))
    again = service.record_notice_seen(test_session, "a", _seen())

    assert again.first_seen_at == datetime(2026, 12, 1, 9, 30)
    assert _rows(test_session) == {("a", NEXT, datetime(2026, 12, 1, 9, 30))}


@pytest.mark.parametrize("version", [CURRENT, "2099-01-01", ""])
def test_예고하지_않은_버전의_확인은_거절하고_기록하지_않는다(test_session, announced, at, version):
    from app.domain.consent.exceptions import ConsentNoticeVersionMismatchError

    with pytest.raises(ConsentNoticeVersionMismatchError):
        service.record_notice_seen(test_session, "a", _seen(version))
    assert _rows(test_session) == set()


def test_예고가_없으면_확인을_거절한다(test_session, at):
    from app.domain.consent.exceptions import ConsentNoticeVersionMismatchError

    assert app_config.settings.CONSENT_NEXT_VERSION is None
    with pytest.raises(ConsentNoticeVersionMismatchError):
        service.record_notice_seen(test_session, "a", _seen())


def test_다른_요청이_먼저_기록했으면_그_행을_두고_실패하지_않는다(test_session, announced, at, monkeypatch):
    from app.crud import consent as crud

    earlier = datetime(2026, 11, 30)
    digest = service.record_notice_seen(test_session, "a", _seen()).digest
    test_session.execute(delete(ConsentNoticeSeen))
    test_session.execute(insert(ConsentNoticeSeen).values(sub="a", version=NEXT, digest=digest, first_seen_at=earlier))
    test_session.expire_all()
    real, calls = crud.get_notice_seen, []

    def not_seen_yet(session, sub, version, digest):
        calls.append(sub)
        return None if len(calls) == 1 else real(session, sub, version, digest)

    monkeypatch.setattr(crud, "get_notice_seen", not_seen_yet)

    row = service.record_notice_seen(test_session, "a", _seen())

    assert row.first_seen_at == earlier
    assert _rows(test_session) == {("a", NEXT, earlier)}


def test_같은_버전의_예고_내용이_바뀐_뒤_확인하면_이전_행을_두고_새_행을_더한다(test_session, announced, at, monkeypatch):
    first = service.record_notice_seen(test_session, "a", _seen())
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_URL", "https://example.com/terms/v2")
    at(SEEN_AT + timedelta(days=1))
    second = service.record_notice_seen(test_session, "a", _seen())

    assert first.digest != second.digest
    assert _digests(test_session) == [first.digest, second.digest]
    assert _rows(test_session) == {("a", NEXT, datetime(2026, 12, 1, 9, 30)), ("a", NEXT, datetime(2026, 12, 2, 9, 30))}


def test_확인_기록의_digest는_같은_내용의_예고_기록과_같다(test_session, announced, at):
    announcement = service.record_announcement(test_session)
    seen = service.record_notice_seen(test_session, "a", _seen())
    assert (seen.version, seen.digest) == (announcement.version, announcement.digest)


def test_계정을_지우면_예고_확인_기록도_지운다(test_session, announced, at, monkeypatch):
    service.record_notice_seen(test_session, "a", _seen())
    service.record_notice_seen(test_session, "b", _seen())
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_MESSAGE", "바뀐 안내")
    service.record_notice_seen(test_session, "a", _seen())

    service.delete_consents(test_session, ["a"])

    assert {sub for sub, _, _ in _rows(test_session)} == {"b"}


# ============ PUT /v1/users/me/consent-notice ============

@pytest.fixture
def client(multi_user_e2e, monkeypatch, announced, at):
    monkeypatch.setattr(app_config.settings, "CONSENT_ENFORCED", True)
    return multi_user_e2e.as_user("user-a")


def _stored() -> set[tuple[str, str, datetime]]:
    from app.db.session import _session_manager

    with _session_manager.get_session() as session:
        return _rows(session)


def test_회원이_예고를_확인하면_204이고_다시_보내도_처음_시각이_남는다(client, at):
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    at(SEEN_AT + timedelta(hours=1))
    assert client.put(PATH, json={"version": NEXT}).status_code == 204

    assert _stored() == {("user-a", NEXT, datetime(2026, 12, 1, 9, 30))}


def test_예고하지_않은_버전을_보내면_409이고_기록하지_않는다(client):
    r = client.put(PATH, json={"version": CURRENT})

    assert r.status_code == 409
    assert r.json()["error_type"] == "ConsentNoticeVersionMismatchError"
    assert _stored() == set()


def test_버전이_없는_본문은_422다(client):
    assert client.put(PATH, json={}).status_code == 422
    assert _stored() == set()


def test_시행_뒤_다시_동의하기_전에도_예고를_확인할_수_있다(client, at):
    """동의가 필요한 회원도 예고 확인은 부를 수 있고, 다른 요청은 428이다"""
    at(EFFECTIVE_AT + timedelta(minutes=1))
    assert client.get("/v1/users/me").json()["consent_required"] is True

    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    assert client.get("/v1/todos").status_code == 428
    assert _stored() == {("user-a", NEXT, datetime(2026, 12, 31, 15, 1))}


def test_확인_기록은_회원마다_따로다(client, multi_user_e2e):
    other = multi_user_e2e.as_user("user-b")
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    assert {sub for sub, _, _ in _stored()} == {"user-a"}
    assert other.put(PATH, json={"version": NEXT}).status_code == 204
    assert {sub for sub, _, _ in _stored()} == {"user-a", "user-b"}


# ============ 프로필의 consent_notice.seen_at ============

def _seen_at(client):
    return client.get("/v1/users/me").json()["consent_notice"]["seen_at"]


def test_예고를_확인하기_전에는_seen_at이_null이고_확인한_뒤에는_그_시각이다(client):
    assert _seen_at(client) is None

    assert client.put(PATH, json={"version": NEXT}).status_code == 204

    assert _seen_at(client) == "2026-12-01T09:30:00+0000"


def test_같은_버전의_예고_내용이_바뀌면_seen_at이_다시_null이고_다시_확인하면_새_시각이다(client, at, monkeypatch):
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT + timedelta(days=7))

    assert _seen_at(client) is None

    at(SEEN_AT + timedelta(days=2))
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    assert _seen_at(client) == "2026-12-03T09:30:00+0000"
    assert _stored() == {("user-a", NEXT, datetime(2026, 12, 1, 9, 30)), ("user-a", NEXT, datetime(2026, 12, 3, 9, 30))}


def test_이전_내용으로_되돌리면_그_내용을_처음_확인한_시각이_다시_보인다(client, at, monkeypatch):
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_MESSAGE", "잠시 바꾼 안내")
    assert _seen_at(client) is None

    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_MESSAGE", None)
    assert _seen_at(client) == "2026-12-01T09:30:00+0000"


def test_한_회원이_확인해도_다른_회원의_seen_at은_null이다(client, multi_user_e2e):
    other = multi_user_e2e.as_user("user-b")
    assert client.put(PATH, json={"version": NEXT}).status_code == 204

    assert _seen_at(client) is not None
    assert _seen_at(other) is None


def test_동의가_필요한_회원도_확인한_뒤_프로필에서_seen_at을_본다(client, at):
    at(EFFECTIVE_AT)
    assert client.put(PATH, json={"version": NEXT}).status_code == 204
    profile = client.get("/v1/users/me").json()
    assert profile["consent_required"] is True
    assert profile["consent_notice"]["seen_at"] == "2026-12-31T15:00:00+0000"
