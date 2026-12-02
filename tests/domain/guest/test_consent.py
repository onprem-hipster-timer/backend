"""게스트의 약관 동의 (app/domain/consent)

- 생성(POST /v1/guests)은 동의를 기록하지 않는다 (test_guest_api.py, test_lookup_create.py)
- GET /v1/guests/me/consent: 게스트 토큰. 지금 동의해야 하는 버전(consent_version), 동의 여부(consent_required),
  예고한 다음 약관(consent_notice)을 돌려준다. Turnstile 토큰은 받지 않는다
- PUT /v1/guests/me/consent: 게스트 토큰. 현재 버전 동의를 기록한다. Turnstile 토큰은 받지 않는다.
  선택 동의인 사용성 분석(analytics)은 회원과 같이 기록하고 바꾼다 (tests/domain/consent/test_service.py)
- CONSENT_ENFORCED면 현재 버전에 동의하지 않은 게스트는 GET·PUT /v1/guests/me/consent, DELETE /v1/guests/me 밖의
  게스트 경로가 428. 동의는 sub마다 따로라 회원과 게스트가 서로의 동의로 통과하지 않는다
- 게스트를 폐기하면(자기 삭제, 리소스 단위 폐기) 동의 기록도 지운다

428은 테스트 전용 라우트로 확인한다. 미팅 경로의 428은 tests/domain/guest/test_meeting_access.py에 있다.
"""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import app.core.config as app_config
from app.core.auth import CurrentUser
from app.core.error_handlers import register_exception_handlers
from app.db.session import _session_manager
from app.domain.consent import service as consent_service
from app.domain.consent.schema.dto import ConsentCreate
from app.domain.guest import service
from app.domain.guest.dependencies import get_current_guest, require_guest_access
from app.domain.guest.host import GuestHostStatus
from app.domain.guest.model import Guest
from app.models.visibility import ResourceType
from tests.domain.guest.helpers import consent_analytics, consent_body, consent_rows, guest_rows, make_guest

CREATE = "/v1/guests"
ME = "/v1/guests/me"
CONSENT = "/v1/guests/me/consent"
TOKEN = {"X-Turnstile-Token": "t"}


@pytest.fixture
def resource(host):
    resource_id = uuid.uuid4()
    host.statuses[resource_id] = GuestHostStatus.OPEN
    return resource_id


@pytest.fixture
def enforced(monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_ENFORCED", True)


@pytest.fixture
def bump_version(monkeypatch):
    def bump():
        monkeypatch.setattr(app_config.settings, "CONSENT_VERSION", "2099-01-01")
    return bump


@pytest.fixture
def routes(guest_client):
    """게스트를 받는 테스트 전용 라우트"""
    test_app = FastAPI()
    register_exception_handlers(test_app)

    @test_app.get("/test/meetings/{meeting_id}")
    async def meeting_for_guest(guest: Guest = Depends(require_guest_access(ResourceType.MEETING, "meeting_id"))):
        return {"guest_id": str(guest.id)}

    @test_app.get("/test/guest")
    async def any_guest(user: CurrentUser = Depends(get_current_guest)):
        return {"sub": user.sub}

    return TestClient(test_app)


def _agree(sub: str) -> None:
    """sub가 현재 약관 버전에 동의한 기록을 바로 남긴다"""
    with _session_manager.get_session() as session:
        consent_service.record_consent(session, sub, ConsentCreate(**consent_body()))
        session.commit()


def _put(client, headers, body=None):
    return client.put(CONSENT, json=consent_body() if body is None else body, headers=headers)


def _get(client, headers) -> dict:
    r = client.get(CONSENT, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def _create(client, resource, name="민수") -> str:
    """POST /v1/guests로 게스트를 만들고 그 identity id를 돌려준다"""
    body = {"resource_type": "meeting", "resource_id": str(resource), "name": name, "password": "1234"}
    assert client.post(CREATE, headers=TOKEN, json=body).status_code == 201
    return next(g.identity_id for g in guest_rows() if g.name == name)


# ============ PUT /v1/guests/me/consent ============

def test_put_records_consent_without_turnstile_token(guest_client, kratos, tokens, turnstile, resource):
    guest = make_guest(kratos, resource)

    r = _put(guest_client, tokens.guest(guest.identity_id))

    assert r.status_code == 204, r.text
    assert consent_rows() == {(guest.identity_id, app_config.settings.CONSENT_VERSION)}
    assert turnstile.requests == []


def test_put_twice_keeps_one_row(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    assert _put(guest_client, headers).status_code == 204
    assert _put(guest_client, headers).status_code == 204
    assert consent_rows() == {(guest.identity_id, app_config.settings.CONSENT_VERSION)}


def test_put_new_version_adds_row(guest_client, kratos, tokens, resource, bump_version):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    first = app_config.settings.CONSENT_VERSION
    assert _put(guest_client, headers).status_code == 204
    bump_version()
    assert _put(guest_client, headers).status_code == 204
    assert consent_rows() == {(guest.identity_id, first), (guest.identity_id, "2099-01-01")}


def test_put_other_version_is_409(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)

    r = _put(guest_client, tokens.guest(guest.identity_id), consent_body("2000-01-01"))

    assert r.status_code == 409
    assert r.json()["error_type"] == "ConsentVersionMismatchError"
    assert r.json()["message"] == "Consent version is not current"
    assert consent_rows() == set()


def test_put_records_and_changes_analytics(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    body = consent_body()

    assert _put(guest_client, headers, {**body, "analytics": True}).status_code == 204
    assert consent_analytics() == {guest.identity_id: True}
    assert _put(guest_client, headers, {**body, "analytics": False}).status_code == 204
    assert consent_analytics() == {guest.identity_id: False}
    assert _put(guest_client, headers, body).status_code == 204
    assert _put(guest_client, headers, {**body, "analytics": None}).status_code == 204
    assert consent_analytics() == {guest.identity_id: False}


def test_put_with_non_boolean_analytics_is_422(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    assert _put(guest_client, headers, {**consent_body(), "analytics": True}).status_code == 204

    assert _put(guest_client, headers, {**consent_body(), "analytics": "no"}).status_code == 422
    assert consent_analytics() == {guest.identity_id: True}


@pytest.mark.parametrize("item", ["age_over_14", "terms", "privacy"])
def test_put_with_item_false_or_missing_is_422(guest_client, kratos, tokens, resource, item):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    body = consent_body()

    assert _put(guest_client, headers, {**body, item: False}).status_code == 422
    del body[item]
    assert _put(guest_client, headers, body).status_code == 422
    assert consent_rows() == set()


def test_put_needs_guest_token(guest_client, kratos, tokens, resource):
    make_guest(kratos, resource)
    assert _put(guest_client, {}).status_code == 401
    assert _put(guest_client, tokens.member()).status_code == 403
    assert consent_rows() == set()


@pytest.mark.asyncio
async def test_put_for_discarded_guest_is_403_and_records_nothing(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    await service.discard_guest(guest.identity_id)

    r = _put(guest_client, headers)

    assert r.status_code == 403
    assert consent_rows() == set()


def test_put_is_404_when_guest_flag_is_off(guest_client, guest_off, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    guest_off()
    assert _put(guest_client, tokens.guest(guest.identity_id)).status_code == 404
    assert consent_rows() == set()


# ============ GET /v1/guests/me/consent ============

def test_동의하기_전에_동의_상태를_읽으면_지금_버전과_동의_필요가_온다(guest_client, kratos, tokens, turnstile, resource, enforced):
    guest = make_guest(kratos, resource)

    body = _get(guest_client, tokens.guest(guest.identity_id))

    assert body == {
        "consent_version": app_config.settings.CONSENT_VERSION,
        "consent_required": True,
        "consent_notice": None,
    }
    assert turnstile.requests == []


def test_동의한_뒤에_동의_상태를_읽으면_동의_필요가_false다(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)

    assert _put(guest_client, headers, consent_body(_get(guest_client, headers)["consent_version"])).status_code == 204

    assert _get(guest_client, headers)["consent_required"] is False


def test_동의_상태는_다른_게스트나_이전_버전의_동의로_바뀌지_않는다(guest_client, kratos, tokens, resource, bump_version):
    guest = make_guest(kratos, resource, name="a")
    other = make_guest(kratos, resource, name="b")
    _agree(guest.identity_id)
    _agree("member-1")

    assert _get(guest_client, tokens.guest(other.identity_id))["consent_required"] is True
    bump_version()
    body = _get(guest_client, tokens.guest(guest.identity_id))
    assert (body["consent_version"], body["consent_required"]) == ("2099-01-01", True)


def test_동의_상태를_읽어도_기록은_생기지_않는다(guest_client, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    _get(guest_client, tokens.guest(guest.identity_id))
    _get(guest_client, tokens.guest(guest.identity_id))
    assert consent_rows() == set()


def test_동의_상태_읽기는_게스트_토큰이_있어야_한다(guest_client, kratos, tokens, resource):
    make_guest(kratos, resource)
    assert guest_client.get(CONSENT).status_code == 401
    r = guest_client.get(CONSENT, headers=tokens.member())
    assert r.status_code == 403
    assert r.json()["error_type"] == _put(guest_client, tokens.member()).json()["error_type"]


def test_동의를_강제하지_않아도_동의_상태는_동의_여부를_그대로_알린다(guest_client, kratos, tokens, resource, monkeypatch):
    monkeypatch.setattr(app_config.settings, "CONSENT_ENFORCED", False)
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)

    assert _get(guest_client, headers)["consent_required"] is True
    assert _put(guest_client, headers).status_code == 204
    assert _get(guest_client, headers)["consent_required"] is False


def test_같은_동의를_다시_보내도_동의_상태는_그대로다(guest_client, kratos, tokens, resource, enforced):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)

    assert _put(guest_client, headers).status_code == 204
    assert _put(guest_client, headers).status_code == 204

    assert _get(guest_client, headers)["consent_required"] is False
    assert consent_rows() == {(guest.identity_id, app_config.settings.CONSENT_VERSION)}


def test_스스로_나간_게스트의_토큰으로_동의_상태를_읽으면_403이다(guest_client, kratos, tokens, resource, enforced):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    assert guest_client.delete(ME, headers={**headers, **TOKEN}).status_code == 204

    r = guest_client.get(CONSENT, headers=headers)

    assert r.status_code == 403
    assert r.json()["error_type"] == "GuestAccessDeniedError"
    assert consent_rows() == set()


@pytest.mark.asyncio
async def test_폐기된_게스트가_동의_상태를_읽으면_403이다(guest_client, kratos, tokens, resource, enforced):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    await service.discard_guest(guest.identity_id)

    r = guest_client.get(CONSENT, headers=headers)

    assert r.status_code == 403
    assert r.json()["error_type"] == "GuestAccessDeniedError"


def test_게스트_기능이_꺼져_있으면_동의_상태_읽기는_404다(guest_client, guest_off, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    guest_off()
    assert guest_client.get(CONSENT, headers=tokens.guest(guest.identity_id)).status_code == 404


# ============ 428 ============

@pytest.mark.parametrize("path", ["meeting", "guest"])
def test_guest_without_current_consent_gets_428_until_it_agrees(
        routes, guest_client, kratos, tokens, resource, enforced, bump_version, path
):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    url = f"/test/meetings/{resource}" if path == "meeting" else "/test/guest"
    _agree(guest.identity_id)
    assert routes.get(url, headers=headers).status_code == 200

    bump_version()
    r = routes.get(url, headers=headers)
    assert r.status_code == 428
    assert r.json()["error_type"] == "ConsentRequiredError"
    assert r.json()["message"] == "consent_required"

    assert _put(guest_client, headers).status_code == 204
    assert routes.get(url, headers=headers).status_code == 200


@pytest.mark.asyncio
async def test_discarded_guest_gets_403_on_resource_route(routes, kratos, tokens, resource, enforced):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    _agree(guest.identity_id)
    await service.discard_guest(guest.identity_id)

    r = routes.get(f"/test/meetings/{resource}", headers=headers)

    assert r.status_code == 403
    assert r.json()["error_type"] == "GuestAccessDeniedError"


def test_방금_만든_게스트는_동의하기_전까지_게스트_경로가_428이고_동의하면_통과한다(
        routes, guest_client, resource, tokens, enforced
):
    identity_id = _create(guest_client, resource)
    headers = tokens.guest(identity_id)
    assert consent_rows() == set()

    for url in (f"/test/meetings/{resource}", "/test/guest"):
        r = routes.get(url, headers=headers)
        assert r.status_code == 428
        assert r.json()["error_type"] == "ConsentRequiredError"

    version = _get(guest_client, headers)["consent_version"]
    assert _put(guest_client, headers, consent_body(version)).status_code == 204

    assert _get(guest_client, headers)["consent_required"] is False
    for url in (f"/test/meetings/{resource}", "/test/guest"):
        assert routes.get(url, headers=headers).status_code == 200


def test_consent_and_self_delete_are_allowed_without_consent(guest_client, kratos, tokens, resource, enforced):
    agreeing = make_guest(kratos, resource, name="동의")
    leaving = make_guest(kratos, resource, name="떠남")

    assert _put(guest_client, tokens.guest(agreeing.identity_id)).status_code == 204
    assert guest_client.delete(ME, headers={**tokens.guest(leaving.identity_id), **TOKEN}).status_code == 204
    assert [g.id for g in guest_rows()] == [agreeing.id]


def test_guest_without_consent_passes_when_not_enforced(routes, kratos, tokens, resource):
    guest = make_guest(kratos, resource)
    assert app_config.settings.CONSENT_ENFORCED is False
    assert routes.get(f"/test/meetings/{resource}", headers=tokens.guest(guest.identity_id)).status_code == 200


def test_member_and_guest_consents_are_separate(routes, guest_client, kratos, tokens, resource, enforced):
    guest = make_guest(kratos, resource)
    member = tokens.member("member-1")
    _agree(guest.identity_id)

    assert routes.get("/test/guest", headers=tokens.guest(guest.identity_id)).status_code == 200
    assert guest_client.get("/v1/todos", headers=member).status_code == 428

    version = guest_client.get("/v1/users/me", headers=member).json()["consent_version"]
    assert guest_client.put("/v1/users/me/consent", headers=member, json=consent_body(version)).status_code == 200
    assert guest_client.get("/v1/todos", headers=member).status_code == 200

    other = make_guest(kratos, resource, name="다른 게스트")
    assert routes.get("/test/guest", headers=tokens.guest(other.identity_id)).status_code == 428


# ============ 예고한 다음 약관의 시행 (CONSENT_NEXT_*) ============

NEXT = "2099-06-01"
EFFECTIVE_AT = datetime(2099, 5, 31, 15, 0, tzinfo=timezone.utc)


@pytest.fixture
def announced(monkeypatch):
    """다음 약관을 예고하고, 시각을 바꾸는 함수를 돌려준다"""
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", NEXT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT)

    def at(when: datetime):
        monkeypatch.setattr(consent_service, "clock", lambda: when)
    return at


def test_동의_상태는_예고가_없으면_consent_notice가_null이고_있으면_예고를_알린다(
        guest_client, kratos, tokens, resource, monkeypatch
):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    _agree(guest.identity_id)
    assert _get(guest_client, headers)["consent_notice"] is None

    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_VERSION", NEXT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_EFFECTIVE_AT", EFFECTIVE_AT)
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_URL", "https://example.com/terms")
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_MESSAGE", "개인정보 보관 기간이 바뀝니다")
    monkeypatch.setattr(consent_service, "clock", lambda: EFFECTIVE_AT - timedelta(seconds=1))
    body = _get(guest_client, headers)

    assert (body["consent_version"], body["consent_required"]) == (app_config.settings.CONSENT_VERSION, False)
    assert body["consent_notice"] == {
        "version": NEXT,
        "effective_at": "2099-05-31T15:00:00+0000",
        "url": "https://example.com/terms",
        "requires_reconsent": True,
        "message": "개인정보 보관 기간이 바뀝니다",
        "in_effect": False,
        "seen_at": None,
    }


def test_시행_뒤에는_이전_버전에_동의한_게스트가_428이고_예고한_버전에_동의하면_통과한다(
        routes, guest_client, kratos, tokens, resource, enforced, announced
):
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    current = app_config.settings.CONSENT_VERSION
    announced(EFFECTIVE_AT - timedelta(seconds=1))
    _agree(guest.identity_id)
    assert routes.get("/test/guest", headers=headers).status_code == 200
    assert _get(guest_client, headers)["consent_version"] == current

    announced(EFFECTIVE_AT)
    assert routes.get("/test/guest", headers=headers).status_code == 428
    body = _get(guest_client, headers)
    assert (body["consent_version"], body["consent_required"]) == (NEXT, True)
    assert body["consent_notice"]["in_effect"] is True
    assert _put(guest_client, headers, consent_body(current)).status_code == 409

    assert _put(guest_client, headers, consent_body(NEXT)).status_code == 204
    assert _get(guest_client, headers)["consent_required"] is False
    assert routes.get("/test/guest", headers=headers).status_code == 200


def test_다시_동의를_받지_않는_예고는_시행_뒤에도_동의할_버전이_그대로다(
        guest_client, kratos, tokens, resource, announced, monkeypatch
):
    monkeypatch.setattr(app_config.settings, "CONSENT_NEXT_REQUIRES_RECONSENT", False)
    guest = make_guest(kratos, resource)
    headers = tokens.guest(guest.identity_id)
    _agree(guest.identity_id)

    announced(EFFECTIVE_AT + timedelta(days=1))
    body = _get(guest_client, headers)

    assert (body["consent_version"], body["consent_required"]) == (app_config.settings.CONSENT_VERSION, False)
    assert (body["consent_notice"]["requires_reconsent"], body["consent_notice"]["in_effect"]) == (False, True)


def test_시행_뒤에_만든_게스트는_예고한_버전에_동의해야_한다(guest_client, tokens, resource, announced):
    announced(EFFECTIVE_AT + timedelta(days=1))
    headers = tokens.guest(_create(guest_client, resource))

    body = _get(guest_client, headers)
    assert (body["consent_version"], body["consent_required"]) == (NEXT, True)
    assert _put(guest_client, headers, consent_body()).status_code == 409
    assert _put(guest_client, headers, consent_body(NEXT)).status_code == 204
    assert {v for _, v in consent_rows()} == {NEXT}


# ============ 폐기 ============

def test_self_delete_removes_consent(guest_client, kratos, tokens, resource):
    identity_id = _create(guest_client, resource)
    assert _put(guest_client, tokens.guest(identity_id)).status_code == 204
    assert consent_rows() == {(identity_id, app_config.settings.CONSENT_VERSION)}

    r = guest_client.delete(ME, headers={**tokens.guest(identity_id), **TOKEN})

    assert r.status_code == 204
    assert consent_rows() == set()


def test_self_delete_removes_analytics_with_consent(guest_client, kratos, tokens, resource):
    leaving = make_guest(kratos, resource, name="떠남")
    staying = make_guest(kratos, resource, name="남음")
    for guest in (leaving, staying):
        assert _put(guest_client, tokens.guest(guest.identity_id), {**consent_body(), "analytics": True}).status_code == 204

    r = guest_client.delete(ME, headers={**tokens.guest(leaving.identity_id), **TOKEN})

    assert r.status_code == 204
    assert consent_analytics() == {staying.identity_id: True}


@pytest.mark.asyncio
async def test_resource_discard_removes_consent_of_its_guests_only(kratos, host, guest_db, resource, bump_version):
    other = uuid.uuid4()
    host.statuses[other] = GuestHostStatus.OPEN
    first = make_guest(kratos, resource, name="a")
    second = make_guest(kratos, resource, name="b")
    elsewhere = make_guest(kratos, other, name="a")
    for sub in (first.identity_id, second.identity_id, elsewhere.identity_id, "member-1"):
        _agree(sub)
    bump_version()
    _agree(first.identity_id)

    assert await service.discard_resource_guests(ResourceType.MEETING, resource) == 2

    assert {sub for sub, _ in consent_rows()} == {elsewhere.identity_id, "member-1"}


@pytest.mark.asyncio
async def test_discard_removes_consent_even_without_guest_row(kratos, guest_db, resource):
    guest = make_guest(kratos, resource)
    _agree(guest.identity_id)
    await service.discard_guest(guest.identity_id)
    _agree(guest.identity_id)

    await service.discard_guest(guest.identity_id)

    assert consent_rows() == set()


@pytest.mark.parametrize("discard", ["guest", "resource"])
@pytest.mark.asyncio
async def test_failed_consent_deletion_keeps_guest_row(kratos, guest_db, resource, monkeypatch, discard):
    """동의 삭제와 게스트 행 삭제는 한 트랜잭션이다"""
    from app.crud import consent as consent_crud

    guest = make_guest(kratos, resource)
    _agree(guest.identity_id)

    def broken(session, subs):
        raise RuntimeError("db down")

    monkeypatch.setattr(consent_crud, "delete_consents", broken)
    with pytest.raises(RuntimeError):
        if discard == "guest":
            await service.discard_guest(guest.identity_id)
        else:
            await service.discard_resource_guests(ResourceType.MEETING, resource)

    assert [g.id for g in guest_rows()] == [guest.id]
    assert consent_rows() == {(guest.identity_id, app_config.settings.CONSENT_VERSION)}
    assert kratos.deleted == []
