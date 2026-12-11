"""계정 상태 도구 오류의 hint (app/mcp/common/hint.py)

- 428 consent_required, 423 account_deletion_pending, 401 account_deleted의 도구 오류에는 status_code·detail 옆에 hint가 있다
- MCP_APP_URL이 있으면 동의·탈퇴 취소 hint에 " at <주소>"가 들어가고, 비어 있으면 빠진다
- 그 밖의 오류에는 hint가 없고, REST 응답은 그대로다
"""
from datetime import datetime

import pytest
from sqlmodel import Session

from app.mcp.common.hint import account_hint
from app.models.account_deletion import AccountDeletion

APP = "https://app.example.com"
CONSENT = (
    "The user has not agreed to the current terms. Ask them to open the app{at}, sign in and agree to the terms, "
    "then try again. Reconnecting does not help."
)
DELETION = (
    "The user has requested account deletion. Ask them to open the app{at} and cancel the deletion to use the "
    "account again."
)
DELETED = "This account has been deleted and cannot be used."


@pytest.fixture(params=["", APP], ids=["주소_없음", "주소_있음"])
def app_url(request, mcp_on):
    mcp_on("MCP_APP_URL", request.param)
    return request.param


def _at(url: str) -> str:
    return f" at {url}" if url else ""


def test_약관에_동의하지_않은_계정의_오류에는_앱에서_동의하라는_hint가_있다(mcp, mcp_on, app_url):
    mcp_on("CONSENT_ENFORCED", True)
    assert mcp.error("list_todos") == {
        "status_code": 428, "detail": "consent_required", "hint": CONSENT.format(at=_at(app_url)),
    }


def test_탈퇴를_신청한_계정의_오류에는_앱에서_취소하라는_hint가_있다(mcp, client, tokens, app_url):
    assert client.post("/v1/users/me/deletion", headers=tokens.member("member-1")).status_code == 200
    assert mcp.error("list_todos") == {
        "status_code": 423, "detail": "account_deletion_pending", "hint": DELETION.format(at=_at(app_url)),
    }


def test_파기한_계정의_hint에는_앱_주소가_없다(mcp, db, app_url):
    with Session(db) as session:
        session.add(AccountDeletion(sub="member-1", purged_at=datetime(2024, 1, 1)))
        session.commit()
    assert mcp.error("list_todos") == {"status_code": 401, "detail": "account_deleted", "hint": DELETED}


def test_계정_상태가_아닌_오류에는_hint가_없다(mcp, mcp_on):
    mcp_on("MCP_APP_URL", APP)
    missing = mcp.error("get_todo", {"todo_id": "00000000-0000-0000-0000-000000000000"})
    invalid = mcp.error("list_todos", {"status": ["FINISHED"]})
    assert "hint" not in missing and missing["status_code"] == 404
    assert "hint" not in invalid and invalid["status_code"] == 422


def test_REST의_계정_상태_오류에는_hint가_없다(client, tokens, mcp_on):
    mcp_on("CONSENT_ENFORCED", True)
    mcp_on("MCP_APP_URL", APP)
    r = client.get("/v1/todos", headers=tokens.member("member-1"))
    assert r.status_code == 428
    assert "hint" not in r.json()
    assert APP not in r.text


@pytest.mark.parametrize("status_code, detail", [
    (401, "invalid_token"), (401, "consent_required"), (428, "account_deleted"), (423, "Account locked"),
    (422, [{"loc": ["query"]}]), (428, None),
])
def test_상태_코드와_detail이_함께_맞지_않으면_hint가_없다(status_code, detail):
    assert account_hint(status_code, detail) is None
