"""
내부 작업 엔드포인트 (/internal/*)

스케줄러가 호출한다. 사용자 인증을 쓰지 않고 엔드포인트마다 정한 토큰으로 확인하며, 공개 OpenAPI 스키마에 넣지 않는다.

- POST /internal/accounts/purge: 하루 한 번 실행. 유예 기간이 지난 탈퇴 계정 파기 (app/domain/user/purge.py)와
  EXPIRED·MISSING 리소스의 게스트 폐기 (app/domain/guest/service.py의 discard_stale_guests).
  응답은 purge_due_accounts의 키(purged, kratos_pending, unverified_removed)와 폐기한 게스트 수 guests_discarded.
  X-Purge-Token이 ACCOUNT_PURGE_TOKEN과 같아야 하고, 설정이 비어 있으면 404
- POST /internal/notifications/dispatch: 보낼 시각이 된 알림을 보낸다 (app/domain/notification/dispatcher.py run_due).
  본문은 없다. 응답은 sent, skipped, failed와 다음에 부를 시각 next_due_at(UTC ISO 8601, 없으면 null). 되풀이하거나 겹쳐 불러도 된다.
  Authorization: Bearer <JWT>의 aud에 NOTIFICATION_DISPATCH_JWT_AUDIENCE가 있고 sub가 NOTIFICATION_DISPATCH_JWT_SUBJECTS에
  있어야 하며(app/core/auth/service_token.py), 두 설정 중 하나라도 비어 있으면 404. 푸시를 껐으면 아무것도 하지 않고 0과 null로 답한다

테스트: tests/test_account_purge_e2e.py, tests/test_unverified_signup_cleanup.py, tests/domain/guest/test_stale_guests.py,
tests/domain/notification/test_dispatch_endpoint.py
"""
import hmac
from datetime import UTC

from fastapi import APIRouter, Header, HTTPException, status
from starlette.concurrency import run_in_threadpool

import app.core.config as app_config
from app.core.auth.service_token import verify_service_token
from app.domain.guest.service import discard_stale_guests
from app.domain.notification.dispatcher import RunResult, run_due
from app.domain.user.purge import purge_due_accounts
from app.models.base import utc_now_naive

router = APIRouter(prefix="/internal", include_in_schema=False)


@router.post("/accounts/purge")
async def purge_accounts(x_purge_token: str | None = Header(default=None)) -> dict[str, int]:
    expected = app_config.settings.ACCOUNT_PURGE_TOKEN
    if not expected:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    if not hmac.compare_digest((x_purge_token or "").encode(), expected.encode()):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED)
    result = await purge_due_accounts()
    result["guests_discarded"] = await discard_stale_guests()
    return result


@router.post("/notifications/dispatch")
async def dispatch_notifications(authorization: str | None = Header(default=None)) -> dict[str, int | str | None]:
    settings = app_config.settings
    audience, subjects = settings.NOTIFICATION_DISPATCH_JWT_AUDIENCE, settings.notification_dispatch_jwt_subjects
    if not (audience and subjects):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)
    await verify_service_token(authorization, audience, subjects)
    result = RunResult(sent=0, skipped=0, failed=0, next_due_at=None)
    if settings.push_enabled:
        result = await run_in_threadpool(run_due, utc_now_naive())
    return {
        "sent": result.sent,
        "skipped": result.skipped,
        "failed": result.failed,
        "next_due_at": result.next_due_at and result.next_due_at.replace(tzinfo=UTC).isoformat(),
    }
