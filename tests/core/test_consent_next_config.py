"""다음 약관 예고 설정 (app/core/config.py CONSENT_NEXT_*)

맞지 않는 조합은 기동(Settings 생성) 때 거절한다. 모든 값은 환경 변수로 넣는다.
"""
from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.core.config import Settings

NEXT = {"CONSENT_VERSION": "2026-11-19", "CONSENT_NEXT_VERSION": "2027-01-01",
        "CONSENT_NEXT_EFFECTIVE_AT": "2027-01-01T00:00:00+09:00"}


@pytest.fixture
def env(monkeypatch):
    for name in ("CONSENT_VERSION", "CONSENT_NEXT_VERSION", "CONSENT_NEXT_EFFECTIVE_AT", "CONSENT_NEXT_URL",
                 "CONSENT_NEXT_REQUIRES_RECONSENT", "CONSENT_NEXT_MESSAGE"):
        monkeypatch.delenv(name, raising=False)

    def apply(**values):
        for name, value in values.items():
            monkeypatch.setenv(name, value)
        return Settings(_env_file=None)
    return apply


def test_예고를_설정하지_않으면_모두_비어_있고_다시_동의를_받는_것이_기본이다(env):
    settings = env()
    assert settings.CONSENT_NEXT_VERSION is None
    assert settings.CONSENT_NEXT_EFFECTIVE_AT is None
    assert settings.CONSENT_NEXT_URL is None
    assert settings.CONSENT_NEXT_MESSAGE is None
    assert settings.CONSENT_NEXT_REQUIRES_RECONSENT is True


def test_환경_변수로_예고를_모두_넣을_수_있다(env):
    settings = env(**NEXT, CONSENT_NEXT_URL="https://example.com/terms/2027-01-01",
                   CONSENT_NEXT_REQUIRES_RECONSENT="false", CONSENT_NEXT_MESSAGE="개인정보 보관 기간이 바뀝니다.")

    assert settings.CONSENT_NEXT_VERSION == "2027-01-01"
    assert settings.CONSENT_NEXT_EFFECTIVE_AT == datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)
    assert settings.CONSENT_NEXT_EFFECTIVE_AT.utcoffset() == timedelta(hours=9)
    assert settings.CONSENT_NEXT_URL == "https://example.com/terms/2027-01-01"
    assert settings.CONSENT_NEXT_REQUIRES_RECONSENT is False
    assert settings.CONSENT_NEXT_MESSAGE == "개인정보 보관 기간이 바뀝니다."


@pytest.mark.parametrize("blank", ["", " ", "\t \n"], ids=["빈_값", "공백", "탭과_줄바꿈"])
def test_빈_값과_공백만_있는_값은_설정하지_않은_것으로_본다(env, blank):
    settings = env(CONSENT_NEXT_VERSION=blank, CONSENT_NEXT_EFFECTIVE_AT=blank, CONSENT_NEXT_URL=blank,
                   CONSENT_NEXT_MESSAGE=blank)
    assert settings.CONSENT_NEXT_VERSION is None
    assert settings.CONSENT_NEXT_EFFECTIVE_AT is None
    assert settings.CONSENT_NEXT_URL is None
    assert settings.CONSENT_NEXT_MESSAGE is None


def test_공백만_있는_버전에_시각을_넣으면_기동을_거절한다(env):
    with pytest.raises(ValidationError):
        env(**{**NEXT, "CONSENT_NEXT_VERSION": "  "})


def test_버전과_주소의_앞뒤_공백은_지우고_안내_문구는_그대로_둔다(env):
    settings = env(**{**NEXT, "CONSENT_NEXT_VERSION": " 2027-01-01 \n"},
                   CONSENT_NEXT_URL="  https://example.com/terms ", CONSENT_NEXT_MESSAGE=" 첫 줄\n둘째 줄 ")
    assert settings.CONSENT_NEXT_VERSION == "2027-01-01"
    assert settings.CONSENT_NEXT_URL == "https://example.com/terms"
    assert settings.CONSENT_NEXT_MESSAGE == " 첫 줄\n둘째 줄 "


@pytest.mark.parametrize("url", ["HTTPS://EXAMPLE.com/Terms", "http://example.com:8080/terms?v=2#change"])
def test_대문자_스킴과_호스트_포트와_쿼리가_있는_주소는_받는다(env, url):
    assert env(**NEXT, CONSENT_NEXT_URL=url).CONSENT_NEXT_URL == url


@pytest.mark.parametrize("value, expected", [
    ("2027-01-01 00:00:00+09:00", datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)),
    ("2026-12-31T15:00:00Z", datetime(2026, 12, 31, 15, 0, tzinfo=timezone.utc)),
], ids=["공백으로_나눈_시각", "Z_표기"])
def test_시간대가_있는_ISO_8601_시각은_받는다(env, value, expected):
    assert env(**{**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": value}).CONSENT_NEXT_EFFECTIVE_AT == expected


def test_시행_시각이_과거여도_기동한다(env):
    settings = env(**{**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": "2000-01-01T00:00:00Z"})
    assert settings.CONSENT_NEXT_EFFECTIVE_AT == datetime(2000, 1, 1, tzinfo=timezone.utc)


@pytest.mark.parametrize("values", [
    {"CONSENT_NEXT_VERSION": "2027-01-01"},
    {"CONSENT_NEXT_EFFECTIVE_AT": "2027-01-01T00:00:00+09:00"},
    {**NEXT, "CONSENT_NEXT_VERSION": "2026-11-19"},
    {**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": "2027-01-01T00:00:00"},
    {**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": "다음 달"},
    {**NEXT, "CONSENT_NEXT_URL": "ftp://example.com/terms"},
    {**NEXT, "CONSENT_NEXT_URL": "javascript:alert(1)"},
    {**NEXT, "CONSENT_NEXT_URL": "example.com/terms"},
    {**NEXT, "CONSENT_NEXT_URL": "https://"},
    {**NEXT, "CONSENT_NEXT_URL": "https://a.b/\nX"},
    {**NEXT, "CONSENT_NEXT_URL": "HTTPS://EXAMPLE.com/x y"},
    {**NEXT, "CONSENT_NEXT_URL": "https://example.com/\tterms"},
    {**NEXT, "CONSENT_NEXT_URL": "https://example.com/\u200bterms"},
    {**NEXT, "CONSENT_NEXT_URL": "https://example.com/\x07"},
    {**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": "1767193200"},
    {**NEXT, "CONSENT_NEXT_EFFECTIVE_AT": "1767193200.5"},
    {**NEXT, "CONSENT_NEXT_MESSAGE": "가" * 1001},
    {"CONSENT_NEXT_URL": "https://example.com/terms"},
    {"CONSENT_NEXT_MESSAGE": "안내"},
], ids=[
    "버전만", "시각만", "현재_버전과_같은_버전", "시간대_없는_시각", "시각이_아닌_값", "ftp_주소", "스크립트_주소",
    "스킴_없는_주소", "호스트_없는_주소", "줄바꿈이_든_주소", "공백이_든_주소", "탭이_든_주소", "보이지_않는_문자가_든_주소",
    "제어_문자가_든_주소", "숫자_시각", "소수_숫자_시각", "너무_긴_안내", "버전_없이_주소", "버전_없이_안내",
])
def test_맞지_않는_예고_설정은_기동을_거절한다(env, values):
    with pytest.raises(ValidationError):
        env(**values)


def test_안내_문구는_1000자까지_받는다(env):
    assert env(**NEXT, CONSENT_NEXT_MESSAGE="가" * 1000).CONSENT_NEXT_MESSAGE == "가" * 1000
