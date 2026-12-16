"""게스트 테스트용 가짜 Kratos admin API와 가짜 게스트 호스트"""
import uuid
from uuid import UUID

import httpx

from app.domain.guest.host import GuestHostStatus

KRATOS_ADMIN = "http://kratos-admin.test"
CONSENT_SESSIONS = "/admin/oauth2/auth/sessions/consent"
LOGIN_SESSIONS = "/admin/oauth2/auth/sessions/login"
TURNSTILE_VERIFY = "http://turnstile.test/siteverify"
TURNSTILE_SECRET = "1x0000000000000000000000000000000AA"  # Cloudflare 테스트 키: 토큰을 한 번만 받는 기록을 쓰지 않는다
TURNSTILE_PRODUCTION_SECRET = "turnstile-production-secret"


class FakeKratos:
    """identity 생성·조회·삭제를 흉내 낸다

    - down: "admin"이 들어 있으면 연결 오류
    - fail_create / fail_list / fail_get: admin 응답을 500으로
    - revoke_status: OAuth2 세션 폐기 경로별 응답 코드 (기본 204). 받은 폐기 요청은 revoked에 (경로, subject)로 남는다
    """

    def __init__(self):
        self.identities: dict[str, dict] = {}
        self.passwords: dict[str, str] = {}
        self.deleted: list[str] = []
        self.down: set[str] = set()
        self.fail_create = False
        self.fail_list = False
        self.fail_get = False
        self.list_requests: list[httpx.Request] = []
        self.revoke_status: dict[str, int] = {}
        self.revoked: list[tuple[str, str]] = []

    # ---- 테스트 준비 ----
    def add_identity(self, schema_id: str, traits: dict, password: str = "", verified: bool = False) -> dict:
        identity_id = str(uuid.uuid4())
        identity = {
            "id": identity_id,
            "schema_id": schema_id,
            "traits": dict(traits),
            "verifiable_addresses": [],
            "created_at": "2026-11-14T00:00:00Z",
        }
        self.identities[identity_id] = identity
        self.passwords[identity_id] = password
        return identity

    def name_of(self, identity_id: str) -> str | None:
        return self.identities[identity_id]["traits"].get("name")

    # ---- admin API ----
    def admin(self, request: httpx.Request) -> httpx.Response:
        if "admin" in self.down:
            raise httpx.ConnectError("admin down", request=request)
        path = request.url.path
        if request.method == "DELETE" and path in (CONSENT_SESSIONS, LOGIN_SESSIONS):
            self.revoked.append((path, request.url.params["subject"]))
            return httpx.Response(self.revoke_status.get(path, 204))
        if request.method == "POST" and path == "/admin/identities":
            if self.fail_create:
                return httpx.Response(500)
            import json
            body = json.loads(request.content)
            identity = self.add_identity(
                body["schema_id"], body["traits"], body["credentials"]["password"]["config"]["password"]
            )
            identity["verifiable_addresses"] = body.get("verifiable_addresses", [])
            return httpx.Response(201, json=identity)
        if request.method == "GET" and path == "/admin/identities":
            self.list_requests.append(request)
            if self.fail_list:
                return httpx.Response(500)
            ids = request.url.params.get_list("ids")
            return httpx.Response(200, json=[self.identities[i] for i in ids if i in self.identities])
        if path.startswith("/admin/identities/"):
            identity_id = path.rsplit("/", 1)[-1]
            if request.method == "GET":
                if self.fail_get:
                    return httpx.Response(500)
                if identity_id not in self.identities:
                    return httpx.Response(404)
                return httpx.Response(200, json=self.identities[identity_id])
            if request.method == "DELETE":
                if identity_id not in self.identities:
                    return httpx.Response(404)
                del self.identities[identity_id]
                self.deleted.append(identity_id)
                return httpx.Response(204)
        return httpx.Response(404)


class FakeTurnstile:
    """Turnstile siteverify. 기본은 통과

    - success: 돌려줄 success 값
    - down / status / body: 연결 오류, 200이 아닌 상태, 그대로 돌려줄 본문
    """

    def __init__(self):
        self.requests: list[httpx.Request] = []
        self.success = True
        self.down = False
        self.status = 200
        self.body: bytes | None = None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("turnstile down", request=request)
        self.requests.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        if self.body is not None:
            return httpx.Response(200, content=self.body)
        return httpx.Response(200, json={"success": self.success, "error-codes": []})


class FakeHost:
    """리소스마다 정한 상태를 돌려주는 게스트 호스트. 정하지 않은 리소스는 MISSING"""

    def __init__(self):
        self.statuses: dict[UUID, GuestHostStatus] = {}

    def guest_status(self, session, resource_id: UUID) -> GuestHostStatus:
        return self.statuses.get(resource_id, GuestHostStatus.MISSING)

    def lock(self, session, resource_id: UUID) -> bool:
        return self.statuses.get(resource_id, GuestHostStatus.MISSING) != GuestHostStatus.MISSING
