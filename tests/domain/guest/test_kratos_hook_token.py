"""Kratos 훅 엔드포인트의 호출 확인 (Authorization: Bearer <JWT>, app/api/kratos_hooks.py)

훅 토큰은 회원 토큰과 같은 발급자·서명 키로 만들고 aud와 sub만 다르다 (conftest의 Tokens.hook).
허용·거절 판정 자체는 tests/domain/guest/test_kratos_hooks.py가 본다.
"""
import logging
import time

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from joserfc import jwt

from app.core.auth import AuthMiddleware
from app.core.auth.audience import ANY_AUDIENCE
from tests.domain.guest.conftest import AUDIENCE, HOOK_AUDIENCE, HOOK_SUBJECT, ISSUER, Tokens, _settings_objects

LOGIN = "/internal/kratos/hooks/login"
SETTINGS = "/internal/kratos/hooks/settings/{}"
NON_GUEST = {"identity_id": "m", "schema_id": "default"}


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _signed_without(tokens: Tokens, claim: str) -> dict:
    """훅 토큰에서 클레임 하나를 뺀다"""
    now = int(time.time())
    body = {"iss": ISSUER, "aud": HOOK_AUDIENCE, "sub": HOOK_SUBJECT, "iat": now - 60, "nbf": now - 60, "exp": now + 600}
    del body[claim]
    return _bearer(jwt.encode({"alg": "ES256", "kid": "guest-test"}, body, tokens.key, algorithms=["ES256"]))


def _hook_with_member_claims(tokens: Tokens) -> dict:
    """aud만 훅 대상이고 나머지는 회원 토큰과 같은 토큰"""
    token = tokens.make(HOOK_SUBJECT, "default", aud=HOOK_AUDIENCE, email="m@example.com", email_verified=True)
    return _bearer(token)


# ============ 401 (토큰 없음, 서명·발급자·만료) ============

def test_공유_키_헤더만_보내면_401(guest_client):
    r = guest_client.post(LOGIN, json=NON_GUEST, headers={"X-Kratos-Hook-Key": "dev-only-kratos-hook-key"})
    assert r.status_code == 401


@pytest.mark.parametrize(
    "authorization",
    ["Bearer", "Bearer ", "Bearer not-a-jwt", "Bearer a.b.c", "Basic dXNlcjpwYXNz", "not-a-jwt"],
    ids=["값_없음", "빈_토큰", "JWT_아님", "점_셋", "다른_방식", "방식_없음"],
)
def test_토큰_모양이_아니면_401(guest_client, authorization):
    r = guest_client.post(LOGIN, json=NON_GUEST, headers={"Authorization": authorization})
    assert r.status_code == 401


def test_bearer는_대소문자를_가리지_않는다(guest_client, tokens):
    token = tokens.hook()["Authorization"].split(" ", 1)[1]
    assert guest_client.post(LOGIN, json=NON_GUEST, headers={"Authorization": f"bearer {token}"}).status_code == 200


@pytest.mark.parametrize("path", [LOGIN, SETTINGS.format("profile")])
def test_다른_키로_서명한_토큰은_401(guest_client, path):
    other = Tokens()  # kid는 같고 키만 다르다
    assert guest_client.post(path, json=NON_GUEST, headers=other.hook()).status_code == 401


def test_발급자가_다른_토큰은_401(guest_client, tokens):
    r = guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.hook(iss="https://other-issuer.example/"))
    assert r.status_code == 401


def test_만료된_토큰은_401(guest_client, tokens):
    now = int(time.time())
    headers = tokens.hook(iat=now - 600, nbf=now - 600, exp=now - 60)
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=headers).status_code == 401


def test_토큰_확인에_실패해도_토큰을_로그에_남기지_않는다(guest_client, caplog):
    headers = Tokens().hook()
    token = headers["Authorization"].split(" ", 1)[1]
    with caplog.at_level(logging.DEBUG):
        assert guest_client.post(LOGIN, json=NON_GUEST, headers=headers).status_code == 401
    assert token not in caplog.text
    assert token.rsplit(".", 1)[1] not in caplog.text


# ============ 403 (aud, sub) ============

@pytest.mark.parametrize("path", [LOGIN, SETTINGS.format("profile")])
def test_aud에_훅_대상이_없으면_403(guest_client, tokens, path):
    assert guest_client.post(path, json=NON_GUEST, headers=tokens.hook(aud="other")).status_code == 403


def test_aud_목록에_훅_대상이_있으면_통과한다(guest_client, tokens):
    r = guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.hook(aud=["other", HOOK_AUDIENCE]))
    assert r.status_code == 200


def test_aud가_없는_토큰은_403(guest_client, tokens):
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=_signed_without(tokens, "aud")).status_code == 403


def test_허용하지_않은_sub는_403(guest_client, tokens):
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.hook(sub="other-client")).status_code == 403


def test_sub가_없는_토큰은_403(guest_client, tokens):
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=_signed_without(tokens, "sub")).status_code == 403


def test_허용한_sub가_여럿이면_그중_하나면_통과한다(guest_client, tokens, monkeypatch):
    for obj in _settings_objects():
        monkeypatch.setattr(obj, "KRATOS_HOOK_JWT_SUBJECTS", "client-a, client-b")
    for sub, expected in [("client-a", 200), ("client-b", 200), (HOOK_SUBJECT, 403), ("client-a, client-b", 403)]:
        r = guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.hook(sub=sub))
        assert r.status_code == expected, sub


# ============ 회원·게스트 토큰과 훅 토큰은 서로의 경로에서 쓰이지 않는다 ============

def test_회원_토큰은_훅_경로에서_403(guest_client, tokens):
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.member()).status_code == 403


def test_게스트_토큰은_훅_경로에서_403(guest_client, tokens):
    assert guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.guest("guest-1")).status_code == 403


def test_훅_토큰으로는_v1에_로그인한_사용자가_되지_않는다(guest_client, tokens):
    assert guest_client.get("/v1/users/me", headers=_hook_with_member_claims(tokens)).status_code == 401
    assert guest_client.get("/v1/users/me", headers=tokens.member()).status_code == 200


def test_인증_미들웨어는_훅_토큰으로_사용자를_정하지_않는다(guest_client, tokens):
    probe = FastAPI()
    probe.add_middleware(AuthMiddleware)

    @probe.get("/probe")
    async def read_state(request: Request):
        user = request.state.current_user
        return {"sub": user.sub if user else None}

    client = TestClient(probe)
    assert client.get("/probe", headers=_hook_with_member_claims(tokens)).json() == {"sub": None}
    assert client.get("/probe", headers=tokens.member("member-1")).json() == {"sub": "member-1"}


def test_회원_aud를_함께_담은_훅_토큰도_훅_경로는_통과한다(guest_client, tokens):
    """aud 목록에 훅 대상이 있으면 다른 값이 함께 있어도 훅 경로는 받는다 (회원 aud를 함께 담지 않는 것은 발급 쪽 설정이다)"""
    r = guest_client.post(LOGIN, json=NON_GUEST, headers=tokens.hook(aud=[AUDIENCE, HOOK_AUDIENCE]))
    assert r.status_code == 200


# ============ 게스트를 끈 상태 ============

@pytest.mark.parametrize("path", [LOGIN, SETTINGS.format("profile")])
def test_게스트를_끄면_맞는_훅_토큰이어도_토큰을_보지_않고_404(guest_client, tokens, guest_off, path, monkeypatch):
    from app.core.auth import oidc_client

    guest_off()
    audiences = []
    original = oidc_client.verify_token

    async def recording(token, policy=None):
        audiences.append(policy)
        return await original(token, policy)

    monkeypatch.setattr(oidc_client, "verify_token", recording)
    assert guest_client.post(path, json=NON_GUEST, headers=tokens.hook()).status_code == 404
    # 인증 미들웨어의 회원 토큰 확인(규칙 없음) 밖에 훅 토큰 확인(ANY_AUDIENCE)은 하지 않는다
    assert ANY_AUDIENCE not in audiences
