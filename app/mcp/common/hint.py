"""
계정 상태 도구 오류의 hint

REST의 계정 확인이 거절한 도구 오류(428 consent_required, 423 account_deletion_pending, 401 account_deleted)에
에이전트가 사용자에게 전할 hint를 붙인다. REST 응답은 그대로다.
약관 동의와 탈퇴 취소는 앱에서만 할 수 있어, MCP_APP_URL이 있으면 그 주소를 hint에 넣는다

테스트: tests/mcp/test_account_hints.py
"""
from typing import Any

import app.core.config as app_config
from app.domain.consent.exceptions import ConsentRequiredError
from app.domain.user.exceptions import AccountDeletedError, AccountDeletionPendingError

# {at}은 MCP_APP_URL이 있으면 " at <주소>", 없으면 빈 문자열
_HINTS = {
    (ConsentRequiredError.status_code, ConsentRequiredError.detail): (
        "The user has not agreed to the current terms. Ask them to open the app{at}, sign in and agree to the terms, "
        "then try again. Reconnecting does not help."
    ),
    (AccountDeletionPendingError.status_code, AccountDeletionPendingError.detail): (
        "The user has requested account deletion. Ask them to open the app{at} and cancel the deletion to use the "
        "account again."
    ),
    (AccountDeletedError.status_code, AccountDeletedError.detail): "This account has been deleted and cannot be used.",
}


def account_hint(status_code: int, detail: Any) -> str | None:
    """계정 상태 오류면 hint, 아니면 None"""
    hint = _HINTS.get((status_code, detail)) if isinstance(detail, str) else None
    if hint is None:
        return None
    url = app_config.settings.MCP_APP_URL
    return hint.format(at=f" at {url}" if url else "")
