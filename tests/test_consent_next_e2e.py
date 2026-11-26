"""예고한 다음 약관의 시행 (CONSENT_NEXT_*)

시행 시각(CONSENT_NEXT_EFFECTIVE_AT) 전에는 CONSENT_VERSION에 동의하고, 그 뒤에는 다시 동의를 받으면 예고한 버전에
동의해야 한다. 재배포 없이 시각만으로 바뀐다. 시각은 app/domain/consent/service.py의 clock을 바꿔 끼운다.
"""
from datetime import datetime, timedelta, timezone

import pytest

import app.core.config as app_config
from app.domain.consent import service as consent_service

CURRENT = "2026-11-19"
NEXT = "2027-01-01"
EFFECTIVE_AT = datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
SCHEDULES = ("/v1/schedules", {"start_date": "2024-01-01T00:00:00Z", "end_date": "2024-01-01T23:59:59Z"})


@pytest.fixture
def client(multi_user_e2e, monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_ENFORCED", True)
    monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", CURRENT)
    return multi_user_e2e.as_user("user-a")


@pytest.fixture
def announce(client, monkeypatch):
    def apply(requires_reconsent: bool = True):
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", NEXT)
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT)
        monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_REQUIRES_RECONSENT", requires_reconsent)
    return apply


@pytest.fixture
def at(monkeypatch):
    def apply(when: datetime):
        monkeypatch.setattr(consent_service, "clock", lambda: when)
    return apply


def _agree(client, version: str):
    return client.put("/v1/users/me/consent",
                      json={"version": version, "age_over_14": True, "terms": True, "privacy": True})


def _schedules(client):
    path, params = SCHEDULES
    return client.get(path, params=params)


def _profile(client) -> dict:
    r = client.get("/v1/users/me")
    assert r.status_code == 200, r.text
    return r.json()


def test_예고가_없으면_프로필과_동의가_지금과_같다(client, at):
    at(datetime(2999, 1, 1, tzinfo=timezone.utc))
    assert _profile(client)["consent_version"] == CURRENT
    assert _agree(client, NEXT).status_code == 409
    assert _agree(client, CURRENT).status_code == 200
    assert _schedules(client).status_code == 200


def test_시행_전에는_이전_버전에_동의한_회원이_막히지_않고_예고한_버전의_동의는_409다(client, announce, at):
    announce()
    at(EFFECTIVE_AT - timedelta(seconds=1))
    assert _agree(client, CURRENT).status_code == 200

    profile = _profile(client)
    assert profile["consent_version"] == CURRENT
    assert profile["consent_required"] is False
    assert _schedules(client).status_code == 200
    r = _agree(client, NEXT)
    assert r.status_code == 409
    assert r.json()["error_type"] == "ConsentVersionMismatchError"


@pytest.mark.parametrize("after", [timedelta(0), timedelta(seconds=1)], ids=["시행_시각", "시행_1초_뒤"])
def test_시행_뒤에는_이전_버전에_동의한_회원이_428이고_예고한_버전에_동의하면_통과한다(
        client, multi_user_e2e, announce, at, monkeypatch, after
):
    from app.core.auth import CurrentUser

    monkeypatch.setattr(CurrentUser, "mock", classmethod(lambda cls: multi_user_e2e.get_user("user-a")))
    announce()
    at(EFFECTIVE_AT - timedelta(seconds=1))
    assert _agree(client, CURRENT).status_code == 200

    at(EFFECTIVE_AT + after)
    profile = _profile(client)
    assert profile["consent_version"] == NEXT
    assert profile["consent_required"] is True
    r = _schedules(client)
    assert r.status_code == 428
    assert r.json()["message"] == "consent_required"
    assert client.post("/v1/graphql", json={"query": "{ __typename }"}).status_code == 428
    assert _agree(client, CURRENT).status_code == 409

    assert _agree(client, NEXT).status_code == 200
    assert _profile(client)["consent_required"] is False
    assert _schedules(client).status_code == 200
    assert client.post("/v1/graphql", json={"query": "{ __typename }"}).status_code == 200


def test_다시_동의를_받지_않는_변경은_시행_뒤에도_아무도_막지_않는다(client, announce, at):
    announce(requires_reconsent=False)
    at(EFFECTIVE_AT - timedelta(seconds=1))
    assert _agree(client, CURRENT).status_code == 200

    at(EFFECTIVE_AT + timedelta(days=1))
    profile = _profile(client)
    assert profile["consent_version"] == CURRENT
    assert profile["consent_required"] is False
    assert _schedules(client).status_code == 200


def test_시행_뒤_다시_기동해도_예고한_버전에_동의해야_한다(client, announce, at, monkeypatch):
    """설정은 그대로 두고 시각만 지난 상태로 새 Settings를 만든다 (재기동)"""
    announce()
    at(EFFECTIVE_AT - timedelta(seconds=1))
    assert _agree(client, CURRENT).status_code == 200

    monkeypatch.setenv("CONSENT_VERSION", CURRENT)
    monkeypatch.setenv("CONSENT_NEXT_VERSION", NEXT)
    monkeypatch.setenv("CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT.isoformat())
    monkeypatch.setenv("CONSENT_ENFORCED", "true")
    monkeypatch.setattr(app_config, "settings", app_config.Settings(_env_file=None))
    at(EFFECTIVE_AT + timedelta(days=3))

    assert _profile(client)["consent_version"] == NEXT
    assert _schedules(client).status_code == 428
    assert _agree(client, NEXT).status_code == 200
    assert _schedules(client).status_code == 200


def test_운영자가_예고한_버전을_CONSENT_VERSION으로_올리고_예고를_지워도_결과가_같다(
        client, multi_user_e2e, announce, at, monkeypatch
):
    other = multi_user_e2e.as_user("user-b")
    announce()
    at(EFFECTIVE_AT - timedelta(seconds=1))
    assert _agree(other, CURRENT).status_code == 200
    at(EFFECTIVE_AT + timedelta(days=1))
    assert _agree(client, NEXT).status_code == 200

    def observed():
        return (_profile(client)["consent_version"], _schedules(client).status_code, _schedules(other).status_code)

    before = observed()
    monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", NEXT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", None)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", None)

    assert before == observed() == (NEXT, 200, 428)


# ============ 프로필의 consent_notice ============

def test_예고가_없으면_프로필의_consent_notice는_null이다(client):
    assert _profile(client)["consent_notice"] is None


def test_시행_전_프로필은_예고를_알리고_아직_시행되지_않았다고_표시한다(client, announce, at, monkeypatch):
    announce()
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_URL", "https://example.com/terms/2027-01-01")
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_MESSAGE", "보관 기간이 바뀝니다.\n자세한 내용은 링크를 보세요.")
    at(EFFECTIVE_AT - timedelta(seconds=1))

    assert _profile(client)["consent_notice"] == {
        "version": NEXT,
        "effective_at": "2026-12-31T15:00:00+0000",
        "url": "https://example.com/terms/2027-01-01",
        "requires_reconsent": True,
        "message": "보관 기간이 바뀝니다.\n자세한 내용은 링크를 보세요.",
        "in_effect": False,
        "seen_at": None,
    }


def test_시행_시각은_설정한_시간대와_상관없이_UTC로_알린다(client, announce, monkeypatch):
    announce()
    kst = timezone(timedelta(hours=9))
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", datetime(2027, 1, 1, 0, 0, tzinfo=kst))

    assert _profile(client)["consent_notice"]["effective_at"] == "2026-12-31T15:00:00+0000"


@pytest.mark.parametrize("requires_reconsent", [True, False])
def test_시행_뒤에도_예고를_지울_때까지_알리고_시행되었다고_표시한다(client, announce, at, requires_reconsent):
    announce(requires_reconsent=requires_reconsent)
    at(EFFECTIVE_AT)

    notice = _profile(client)["consent_notice"]
    assert notice["in_effect"] is True
    assert notice["requires_reconsent"] is requires_reconsent
    assert notice["url"] is None and notice["message"] is None


def test_동의_응답에도_예고가_담긴다(client, announce, at):
    announce()
    at(EFFECTIVE_AT - timedelta(seconds=1))
    r = _agree(client, CURRENT)
    assert r.status_code == 200
    assert r.json()["consent_notice"]["version"] == NEXT
