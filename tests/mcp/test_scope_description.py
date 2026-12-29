"""scope가 모자란 403의 설명 (app/core/auth/mcp.py _insufficient_scope)

- WWW-Authenticate의 error_description과 본문의 detail이 같은 설명이고, error와 scope는 그대로다
- 설명은 토큰에 없는 권한만 적는다. 읽기 권한은 승인 화면에서 켜는 것이 아니라 다시 연결하면 생긴다
- MCP_CONNECTED_APPS_URL이 있으면 " at <주소>"가 들어가고, 비어 있으면 빠진다
- 쓰기 세션의 확인이 거절한 도구 오류도 detail이 같은 설명이다
"""
import re

import pytest

from tests.mcp.conftest import METADATA, READ, VISIBILITY, WRITE, Mcp, mcp_token

APPS = "https://account.example.com/connections"
TODO = {"todo": {"title": "할 일"}}
PUBLIC = {"resource_type": "todo", "resource_id": "00000000-0000-0000-0000-000000000001", "changes": {"level": "public"}}
WRITE_LABEL = "write permission"
VISIBILITY_LABEL = "permission to change who can see items"
# RFC 6750 3의 error_description에 쓸 수 있는 문자
DESCRIPTION = re.compile(r"[\x20-\x21\x23-\x5B\x5D-\x7E]+")


def _explanation(missing: str, reconnect: str, at: str = "") -> str:
    return (
        f"This connection was approved without {missing}. Permissions are chosen when the connection is approved and "
        f"cannot be changed afterwards. The user can disconnect it{at} and {reconnect}. A token issued earlier stays "
        "valid until it expires, so if this error continues after that, disconnecting this server in this app and "
        "connecting again clears it."
    )


def _turn_on(label: str) -> str:
    return f"turn on {label} on the approval screen when connecting again"


@pytest.fixture(autouse=True)
def no_apps_url(mcp_on):
    mcp_on("MCP_CONNECTED_APPS_URL", "")


@pytest.mark.parametrize(
    ("scopes", "tool", "arguments", "scope", "expected"),
    [
        ((READ,), "create_todo", TODO, "mcp:read mcp:write", _explanation(WRITE_LABEL, _turn_on(WRITE_LABEL))),
        ((READ, WRITE), "set_visibility", PUBLIC, "mcp:read mcp:visibility",
         _explanation(VISIBILITY_LABEL, _turn_on(VISIBILITY_LABEL))),
        ((WRITE,), "create_todo", TODO, "mcp:read mcp:write", _explanation("read permission", "connect again")),
        ((), "list_todos", {}, "mcp:read", _explanation("read permission", "connect again")),
        ((), "create_todo", TODO, "mcp:read mcp:write",
         _explanation(f"read permission and {WRITE_LABEL}", _turn_on(WRITE_LABEL))),
        ((), "set_visibility", PUBLIC, "mcp:read mcp:visibility",
         _explanation(f"read permission and {VISIBILITY_LABEL}", _turn_on(VISIBILITY_LABEL))),
    ],
    ids=["쓰기", "공개_범위", "쓰기_도구에_읽기", "읽기", "읽기와_쓰기", "읽기와_공개_범위"],
)
def test_권한이_모자란_토큰으로_도구를_부르면_없는_권한을_설명한다(client, tokens, scopes, tool, arguments, scope, expected):
    r = Mcp(client, mcp_token(tokens, *scopes)).call(tool, arguments)
    assert r.status_code == 403
    assert r.json() == {"detail": expected}
    assert r.headers["WWW-Authenticate"] == (
        f'Bearer error="insufficient_scope", scope="{scope}", error_description="{expected}", '
        f'resource_metadata="{METADATA}"'
    )


@pytest.mark.parametrize(
    ("scopes", "missing", "reconnect"),
    [((READ,), WRITE_LABEL, _turn_on(WRITE_LABEL)), ((WRITE,), "read permission", "connect again")],
    ids=["쓰기", "읽기"],
)
def test_연결된_앱_주소가_있으면_설명에_그_주소가_들어간다(client, tokens, mcp_on, scopes, missing, reconnect):
    mcp_on("MCP_CONNECTED_APPS_URL", APPS)
    r = Mcp(client, mcp_token(tokens, *scopes)).call("create_todo", TODO)
    assert r.json()["detail"] == _explanation(missing, reconnect, at=f" at {APPS}")


def test_설정이_받는_주소의_특수_문자는_error_description에_그대로_쓸_수_있다(client, tokens, mcp_on):
    from app.core.config import Settings

    url = "https://account.example.com/%EC%97%B0%EA%B2%B0?a={b}&c='d',[e]#f"
    mcp_on("MCP_CONNECTED_APPS_URL", Settings(MCP_CONNECTED_APPS_URL=url).MCP_CONNECTED_APPS_URL)
    r = Mcp(client, mcp_token(tokens, READ)).call("create_todo", TODO)
    description = re.search(r'error_description="([^"]*)", resource_metadata=', r.headers["WWW-Authenticate"])[1]
    assert DESCRIPTION.fullmatch(description)
    assert f" at {url} and " in description


def test_scope_이름을_바꿔도_같은_권한으로_설명한다(client, tokens, mcp_on):
    mcp_on("MCP_WRITE_SCOPE", "calendar.write")
    r = Mcp(client, mcp_token(tokens, READ, WRITE)).call("create_todo", TODO)
    assert r.json()["detail"] == _explanation(WRITE_LABEL, _turn_on(WRITE_LABEL))


@pytest.mark.parametrize(
    ("scopes", "tool", "arguments", "label"),
    [((READ, VISIBILITY), "create_todo", TODO, WRITE_LABEL), ((READ, WRITE), "set_visibility", PUBLIC, VISIBILITY_LABEL)],
    ids=["쓰기", "공개_범위"],
)
def test_쓰기_세션의_확인이_거절하면_도구_오류의_detail이_설명이다(
        client, tokens, mcp_on, monkeypatch, scopes, tool, arguments, label,
):
    import app.mcp.server as server

    monkeypatch.setattr(server, "called_tool_by_headers", lambda scope: None)
    mcp_on("MCP_CONNECTED_APPS_URL", APPS)
    assert Mcp(client, mcp_token(tokens, *scopes)).error(tool, arguments) == {
        "status_code": 403, "detail": _explanation(label, _turn_on(label), at=f" at {APPS}"),
    }


def test_모든_권한이_있는_토큰은_그대로_도구를_쓴다(mcp):
    assert mcp.ok("create_todo", TODO)["title"] == "할 일"


def test_OIDC를_끄면_토큰_없이_그대로_도구를_쓴다(client, mcp_on):
    mcp_on("OIDC_ENABLED", False)
    assert Mcp(client, {}).ok("create_todo", TODO)["title"] == "할 일"
