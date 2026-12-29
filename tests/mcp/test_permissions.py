"""MCP 도구의 권한 (scope, 토큰 종류, 계정 상태, 리소스 주인, 세션 종류)

- 읽기 scope만 있는 토큰은 목록·조회만 되고, 쓰기 도구는 도구를 실행하기 전에 403과 scope 요구로 거절되며 아무것도 바뀌지 않는다
- set_visibility는 쓰기 scope 대신 공개 범위 scope를 요구한다. 공개 범위 scope로는 다른 쓰기 도구를 부르지 못한다
- 앱 토큰·검증하지 못한 토큰은 401 invalid_token, 게스트의 MCP 토큰은 403, 서명 키를 받지 못하면 503
- 파기한 계정, 탈퇴를 신청한 계정, 약관에 동의하지 않은 계정(CONSENT_ENFORCED)은 REST와 같은 오류에 hint가 붙는다
- 다른 사람의 일정·할 일은 없는 것과 같은 오류다. 공유받은 것은 볼 수만 있다
- 읽기 도구는 읽기 세션(PostgreSQL에서 READ ONLY)만 열고 DB를 바꾸는 문을 실행하지 않는다. 쓰기 도구는 쓰기 세션으로만 바꾼다
"""
import time
import uuid
from contextlib import contextmanager
from datetime import datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import event
from sqlmodel import Session, select

from app.main import app
from app.mcp.common.tool import McpTool
from app.mcp.registry import TOOLS
from app.mcp.server import _tools
from app.models.todo import Todo
from tests.domain.guest.conftest import Tokens
from tests.mcp.conftest import (
    END, INVALID_CHALLENGE, LEGACY, MEETING, MISSING, MODERN, RANGE, READ, READ_CHALLENGE, START, VISIBILITY,
    VISIBILITY_CHALLENGE, WRITE, WRITE_CHALLENGE, Mcp, mcp_token, reset_tool_definitions,
)

@pytest.fixture
def items(items, mcp):
    """conftest의 items에 그 미팅의 member-1 참여자를 더한 것"""
    participant = mcp.ok("join_meeting", {"meeting_id": items["meeting"], "participant": {"display_name": "나"}})
    return {**items, "participant": participant["id"]}



def sample_arguments(ids: dict) -> dict[str, dict]:
    """도구마다 그 도구가 성공하는 인자. 도구를 더하면 여기에도 더한다 (test_모든_도구의_시험_인자가_있다)"""
    return {
        "list_schedules": dict(RANGE),
        "get_schedule": {"schedule_id": ids["schedule"]},
        "create_schedule": {"schedule": {"title": "새 회의", "start_time": START, "end_time": END}},
        "update_schedule": {"schedule_id": ids["schedule"], "changes": {"title": "바뀐 회의"}},
        "delete_schedule": {"schedule_id": ids["schedule"]},
        "list_todos": {},
        "get_todo": {"todo_id": ids["todo"]},
        "create_todo": {"todo": {"title": "새 할 일"}},
        "update_todo": {"todo_id": ids["todo"], "changes": {"status": "DONE"}},
        "delete_todo": {"todo_id": ids["todo"]},
        "list_todo_groups": {},
        "create_todo_group": {"group": {"name": "새 그룹", "color": "#FF5733"}},
        "list_meetings": {},
        "get_meeting": {"meeting_id": ids["meeting"]},
        "create_meeting": {"meeting": {**MEETING, "title": "새 회식"}},
        "update_meeting": {"meeting_id": ids["meeting"], "changes": {"title": "바뀐 회식"}},
        "delete_meeting": {"meeting_id": ids["meeting"]},
        "join_meeting": {"meeting_id": ids["meeting"], "participant": {"display_name": "새 이름"}},
        "set_meeting_availability": {
            "meeting_id": ids["meeting"], "participant_id": ids["participant"],
            "time_slots": [{"start_time": "2024-01-08T09:00:00Z", "end_time": "2024-01-08T10:00:00Z"}],
        },
        "get_meeting_availability": {"meeting_id": ids["meeting"]},
        "get_meeting_result": {"meeting_id": ids["meeting"]},
        "list_tag_groups": {},
        "get_visibility": {"resource_type": "meeting", "resource_id": ids["meeting"]},
        "set_visibility": {"resource_type": "meeting", "resource_id": ids["meeting"], "changes": {"level": "public"}},
    }


# 도구가 붙은 REST 경로의 메서드는 앱에서 읽는다 (GET이면 읽기 도구)
READ_TOOLS = sorted(name for name, entry in _tools(app).items() if not entry.writes)
WRITE_TOOLS = sorted(name for name, entry in _tools(app).items() if entry.writes)
# 쓰기 scope 대신 공개 범위 scope를 요구하는 도구
VISIBILITY_TOOLS = ["set_visibility"]
OTHER_WRITE_TOOLS = [name for name in WRITE_TOOLS if name not in VISIBILITY_TOOLS]
# 다른 사람에게 보이는 내용을 바꿀 수 있는 도구
OPEN_WORLD_TOOLS = [
    "join_meeting", "set_meeting_availability", "set_visibility", "update_meeting", "update_schedule", "update_todo",
]


def _challenge(name: str) -> str:
    """name의 도구를 부를 scope가 모자랄 때의 WWW-Authenticate"""
    return VISIBILITY_CHALLENGE if name in VISIBILITY_TOOLS else WRITE_CHALLENGE


def _snapshot(mcp) -> tuple:
    return (
        mcp.ok("list_schedules", RANGE)["items"], mcp.ok("list_todos")["items"], mcp.ok("list_todo_groups")["items"],
        mcp.ok("list_meetings")["items"],
    )


def test_모든_도구의_시험_인자가_있다():
    assert set(sample_arguments({"schedule": "", "todo": "", "meeting": "", "participant": ""})) == set(TOOLS)
    assert READ_TOOLS == [
        "get_meeting", "get_meeting_availability", "get_meeting_result", "get_schedule", "get_todo", "get_visibility",
        "list_meetings", "list_schedules", "list_tag_groups", "list_todo_groups", "list_todos",
    ]


@pytest.fixture
def shared_items(items, rest) -> dict:
    """items의 미팅에 공개 범위(friends)를 정한 것. get_visibility는 공개 범위가 있어야 성공한다"""
    assert rest.put(f"/v1/visibility/meeting/{items['meeting']}", {"level": "friends"}).status_code == 200
    return items


# ============ scope ============

@pytest.mark.parametrize("name", READ_TOOLS)
def test_읽기_scope만_있는_토큰으로_목록과_조회가_된다(reader, shared_items, name):
    reader.ok(name, sample_arguments(shared_items)[name])


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_읽기_scope만_있는_토큰의_쓰기_도구는_실행_전에_403이고_아무것도_바뀌지_않는다(reader, mcp, items, db_sessions, name):
    before = _snapshot(mcp)
    opened = len(db_sessions.opened)
    r = reader.call(name, sample_arguments(items)[name])
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == _challenge(name)
    assert len(db_sessions.opened) == opened
    assert _snapshot(mcp) == before


@pytest.mark.parametrize("name", WRITE_TOOLS)
@pytest.mark.parametrize("scopes", [(), (WRITE,), (VISIBILITY,)], ids=["scope_없음", "쓰기만", "공개_범위만"])
def test_읽기_scope가_없는_토큰의_쓰기_도구는_읽기_scope와_도구의_scope를_한_번에_요구한다(client, tokens, items, name, scopes):
    r = Mcp(client, mcp_token(tokens, *scopes)).call(name, sample_arguments(items)[name])
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == _challenge(name)


@pytest.mark.parametrize("name", READ_TOOLS)
def test_scope가_없는_토큰의_읽기_도구는_읽기_scope만_요구한다(client, tokens, items, name):
    r = Mcp(client, mcp_token(tokens)).call(name, sample_arguments(items)[name])
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == READ_CHALLENGE


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_읽기_쓰기_공개_범위_scope가_모두_있으면_쓰기_도구가_된다(mcp, items, name):
    mcp.ok(name, sample_arguments(items)[name])


def _meeting_level(mcp, items) -> str | None:
    """미팅의 공개 범위 수준. 정하지 않았으면 None"""
    return mcp.ok("get_meeting", {"meeting_id": items["meeting"]}).get("visibility_level")


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_공개_범위_scope가_없는_토큰으로_공개_범위를_바꾸면_실행_전에_403이고_바뀌지_않는다(
        client, tokens, mcp, items, db_sessions, version,
):
    before = _meeting_level(mcp, items)
    opened = len(db_sessions.opened)
    r = Mcp(client, mcp_token(tokens, READ, WRITE), version).call(
        "set_visibility", sample_arguments(items)["set_visibility"],
    )
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == VISIBILITY_CHALLENGE
    assert len(db_sessions.opened) == opened
    assert _meeting_level(mcp, items) == before


@pytest.mark.parametrize("version", [MODERN, LEGACY])
def test_쓰기_scope_없이_공개_범위_scope가_있으면_공개_범위를_바꾸고_남는다(client, tokens, mcp, items, version):
    sharer = Mcp(client, mcp_token(tokens, READ, VISIBILITY), version)
    assert sharer.ok("set_visibility", sample_arguments(items)["set_visibility"])["level"] == "public"
    assert _meeting_level(mcp, items) == "public"


@pytest.mark.parametrize("name", OTHER_WRITE_TOOLS)
def test_쓰기_scope_없이_공개_범위_scope만_있으면_다른_쓰기_도구는_403이고_바뀌지_않는다(client, tokens, mcp, items, name):
    before = _snapshot(mcp)
    r = Mcp(client, mcp_token(tokens, READ, VISIBILITY)).call(name, sample_arguments(items)[name])
    assert r.status_code == 403
    assert r.headers["WWW-Authenticate"] == WRITE_CHALLENGE
    assert _snapshot(mcp) == before


@pytest.mark.parametrize("scopes", [(READ,), (READ, WRITE), (READ, VISIBILITY)], ids=["읽기만", "읽기_쓰기", "읽기_공개_범위"])
def test_도구_목록에는_토큰의_scope와_상관없이_모든_도구가_있다(client, tokens, scopes):
    tools = Mcp(client, mcp_token(tokens, *scopes)).post("tools/list").json()["result"]["tools"]
    assert sorted(tool["name"] for tool in tools) == sorted(TOOLS)


@pytest.mark.parametrize("scope", ["MCP_VISIBLITY_SCOPE", "MCP_READ_SCOPE", "mcp:visibility", "OIDC_AUDIENCE"])
def test_도구의_scope가_쓰기나_공개_범위_scope의_설정_이름이_아니면_도구를_정의할_때_실패한다(scope):
    with pytest.raises(ValidationError, match="scope"):
        TOOLS["set_visibility"].model_validate({**dict(TOOLS["set_visibility"]), "scope": scope})


def test_scope_문자열_클레임도_읽는다(client, tokens):
    headers = {"Authorization": f"Bearer {tokens.make('member-1', 'default', aud=['https://mcp.example.com'], scope='mcp:read mcp:write')}"}
    Mcp(client, headers).ok("create_todo", {"todo": {"title": "scope 문자열"}})


# ============ 토큰 종류 ============

def test_앱_토큰은_401이다(client, tokens, db_sessions):
    r = Mcp(client, tokens.member("member-1")).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE
    assert db_sessions.opened == []


def test_앞단_경로_접두사_아래에서도_앱_토큰은_401이다(client, tokens, db_sessions):
    from fastapi.testclient import TestClient

    from tests.mcp.conftest import ACCEPT, LEGACY

    r = TestClient(client.app, root_path="/api").post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        headers={**ACCEPT, "MCP-Protocol-Version": LEGACY, **tokens.member("member-1")},
    )
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE
    assert db_sessions.opened == []


def test_게스트의_MCP_토큰은_403이다(client, tokens, db_sessions):
    r = Mcp(client, mcp_token(tokens, READ, WRITE, sub="guest-1", schema_id="guest")).call("list_todos")
    assert r.status_code == 403
    assert r.json() == {"detail": "Guest accounts cannot use this endpoint"}
    assert db_sessions.opened == []


def test_schema_id가_없는_MCP_토큰은_401이다(client, tokens):
    token = tokens.make("member-1", None, aud=["https://mcp.example.com"], scp=[READ, WRITE])
    r = Mcp(client, {"Authorization": f"Bearer {token}"}).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


@pytest.mark.parametrize("authorization", ["Bearer not-a-jwt", "bearer not-a-jwt"])
def test_토큰_모양이_아닌_Bearer_토큰은_401_invalid_token이다(client, authorization):
    r = Mcp(client, {"Authorization": authorization}).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


@pytest.mark.parametrize("authorization", ["Basic dXNlcjpwYXNz", "Bearer"])
def test_Bearer_토큰이_없는_Authorization은_토큰이_없는_요청과_같은_401이다(client, authorization):
    from tests.mcp.conftest import MISSING_CHALLENGE

    r = Mcp(client, {"Authorization": authorization}).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == MISSING_CHALLENGE


def test_소문자_bearer로_보낸_MCP_토큰도_받는다(client, tokens):
    token = mcp_token(tokens, READ)["Authorization"].removeprefix("Bearer ")
    assert Mcp(client, {"Authorization": f"bearer {token}"}).ok("list_todos")["items"] == []


def test_만료된_MCP_토큰은_401이다(client, tokens):
    now = int(time.time())
    headers = mcp_token(tokens, READ, WRITE, iat=now - 600, nbf=now - 600, exp=now - 60)
    r = Mcp(client, headers).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


def test_다른_키로_서명한_MCP_토큰은_401이다(client):
    r = Mcp(client, mcp_token(Tokens(), READ, WRITE)).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


def test_서명_키를_받지_못하면_401이_아니라_503이다(client, tokens, monkeypatch, db_sessions):
    from fastapi import HTTPException

    from app.core.auth import oidc_client

    async def unavailable():
        raise HTTPException(status_code=503, detail="JWKS unavailable")

    monkeypatch.setattr(oidc_client, "get_jwks", unavailable)
    r = Mcp(client, mcp_token(tokens, READ, WRITE)).call("list_todos")
    assert r.status_code == 503
    assert "WWW-Authenticate" not in r.headers
    assert db_sessions.opened == []


def test_aud에_다른_서버가_있어도_MCP_resource가_없으면_401이다(client, tokens):
    headers = mcp_token(tokens, READ, WRITE, aud=["https://mcp.example.com.evil", "https://other.example.com"])
    r = Mcp(client, headers).call("list_todos")
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"] == INVALID_CHALLENGE


# ============ 계정 상태 ============

def _without_hint(error: dict) -> dict:
    """도구 오류에서 hint를 뺀 것. 계정 상태 오류에는 hint가 있어야 한다 (내용은 tests/mcp/test_account_hints.py)"""
    assert error.get("hint")
    return {key: value for key, value in error.items() if key != "hint"}


def _mark_deleted(engine, sub: str):
    from app.models.account_deletion import AccountDeletion

    with Session(engine) as session:
        session.add(AccountDeletion(sub=sub, purged_at=datetime(2024, 1, 1)))
        session.commit()


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_파기한_계정은_모든_도구가_REST와_같은_오류다(mcp, items, db, name):
    _mark_deleted(db, "member-1")
    error = mcp.error(name, sample_arguments(items)[name])
    assert _without_hint(error) == {"status_code": 401, "detail": "account_deleted"}


def test_파기한_계정의_쓰기는_아무것도_바꾸지_않는다(mcp, items, db):
    _mark_deleted(db, "member-1")
    mcp.error("delete_todo", {"todo_id": items["todo"]})
    with Session(db) as session:
        assert session.get(Todo, uuid.UUID(items["todo"])) is not None


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_탈퇴를_신청한_계정은_모든_도구가_REST와_같은_오류다(mcp, client, tokens, items, name):
    rest = tokens.member("member-1")
    assert client.post("/v1/users/me/deletion", headers=rest).status_code == 200
    expected = client.get("/v1/todos", headers=rest)
    assert _without_hint(mcp.error(name, sample_arguments(items)[name])) == {
        "status_code": expected.status_code, "detail": expected.json()["message"],
    }


def test_탈퇴를_취소하면_다시_된다(mcp, client, tokens):
    rest = tokens.member("member-1")
    client.post("/v1/users/me/deletion", headers=rest)
    assert mcp.error("list_todos")["status_code"] == 423
    client.delete("/v1/users/me/deletion", headers=rest)
    mcp.ok("list_todos")


@pytest.fixture
def consent_enforced(mcp_on):
    mcp_on("CONSENT_ENFORCED", True)


def _agree(client, headers):
    version = client.get("/v1/users/me", headers=headers).json()["consent_version"]
    r = client.put("/v1/users/me/consent", headers=headers,
                   json={"version": version, "age_over_14": True, "terms": True, "privacy": True})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_약관에_동의하지_않은_계정은_모든_도구가_REST와_같은_오류다(mcp, client, tokens, items, consent_enforced, name):
    expected = client.get("/v1/todos", headers=tokens.member("member-1"))
    assert expected.status_code == 428
    error = mcp.error(name, sample_arguments(items)[name])
    assert _without_hint(error) == {"status_code": 428, "detail": "consent_required"}


def test_약관에_동의하면_도구가_된다(mcp, client, tokens, consent_enforced):
    _agree(client, tokens.member("member-1"))
    mcp.ok("create_todo", {"todo": {"title": "동의 뒤"}})


def test_앱을_쓴_적_없는_회원은_약관에_동의하지_않은_회원이다(client, tokens, db, consent_enforced):
    from app.models.user_profile import UserProfile

    newcomer = Mcp(client, mcp_token(tokens, READ, WRITE, sub="newcomer"))
    assert _without_hint(newcomer.error("list_todos")) == {"status_code": 428, "detail": "consent_required"}
    with Session(db) as session:
        assert session.get(UserProfile, "newcomer") is None


def test_약관_확인을_끄면_앱을_쓴_적_없는_회원도_쓰고_프로필은_만들지_않는다(client, tokens, db):
    from app.models.user_profile import UserProfile

    newcomer = Mcp(client, mcp_token(tokens, READ, WRITE, sub="newcomer"))
    newcomer.ok("create_todo", {"todo": {"title": "처음"}})
    with Session(db) as session:
        assert session.get(UserProfile, "newcomer") is None


def test_도구_목록은_계정_상태와_상관없이_DB에_닿지_않는다(mcp, db, db_sessions):
    _mark_deleted(db, "member-1")
    opened = len(db_sessions.opened)
    assert len(mcp.post("tools/list").json()["result"]["tools"]) == len(TOOLS)
    assert len(db_sessions.opened) == opened


# ============ 다른 사람의 리소스 ============


def _missing_like(mcp, name: str, arguments: dict, missing_arguments: dict):
    assert mcp.error(name, arguments) == mcp.error(name, missing_arguments)


@pytest.mark.parametrize(
    ("name", "key", "extra"),
    [
        ("get_schedule", "schedule_id", {}),
        ("update_schedule", "schedule_id", {"changes": {"title": "남의 것"}}),
        ("delete_schedule", "schedule_id", {}),
        ("get_todo", "todo_id", {}),
        ("update_todo", "todo_id", {"changes": {"status": "DONE"}}),
        ("delete_todo", "todo_id", {}),
        ("get_meeting", "meeting_id", {}),
        ("update_meeting", "meeting_id", {"changes": {"title": "남의 것"}}),
        ("delete_meeting", "meeting_id", {}),
    ],
)
def test_다른_사람의_일정과_할_일은_없는_것과_같다(mcp, other, items, name, key, extra):
    target = items[key.removesuffix("_id")]
    before = _snapshot(mcp)
    _missing_like(other, name, {key: target, **extra}, {key: MISSING, **extra})
    assert _snapshot(mcp) == before


def test_다른_사람의_반복_일정_회차도_없는_것과_같다(mcp, other):
    series = mcp.ok("create_schedule", {"schedule": {
        "title": "주간", "start_time": START, "end_time": END, "recurrence_rule": "FREQ=WEEKLY",
    }})
    instance = mcp.ok("list_schedules", RANGE)["items"][1]["instance_start"]
    for name, extra in (("get_schedule", {}), ("update_schedule", {"changes": {"title": "x"}}), ("delete_schedule", {})):
        _missing_like(other, name, {"schedule_id": series["id"], "instance_start": instance, **extra},
                      {"schedule_id": MISSING, "instance_start": instance, **extra})
    assert len(mcp.ok("list_schedules", RANGE)["items"]) == 5


def test_다른_사람의_목록에는_보이지_않는다(other, items):
    assert other.ok("list_schedules", {**RANGE, "scope": "all"})["items"] == []
    assert other.ok("list_todos", {"scope": "all"})["items"] == []
    assert other.ok("list_meetings")["items"] == []


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("create_todo", lambda ids: {"todo": {"title": "남의 부모", "parent_id": ids["todo"]}}),
        ("create_todo", lambda ids: {"todo": {"title": "남의 그룹", "todo_group_id": ids["group"]}}),
        ("create_schedule", lambda ids: {"schedule": {
            "title": "남의 그룹", "start_time": START, "end_time": END, "create_todo_options": {"todo_group_id": ids["group"]},
        }}),
    ],
    ids=["부모_할_일", "할_일_그룹", "일정과_함께_만드는_할_일의_그룹"],
)
def test_다른_사람의_할_일이나_그룹을_가리켜_만들_수_없다(mcp, other, items, name, arguments):
    items["group"] = mcp.ok("get_todo", {"todo_id": items["todo"]})["todo_group_id"]
    refused = other.error(name, arguments(items))
    assert refused["status_code"] in (400, 404)
    assert other.ok("list_todos")["items"] == []


def test_공유받은_일정은_볼_수만_있다(mcp, other, client, tokens, items):
    r = client.put(f"/v1/visibility/schedule/{items['schedule']}", json={"level": "public"},
                   headers=tokens.member("member-1"))
    assert r.status_code == 200, r.text

    shared = other.ok("get_schedule", {"schedule_id": items["schedule"]})
    assert shared["is_shared"] is True
    assert [item["id"] for item in other.ok("list_schedules", {**RANGE, "scope": "shared"})["items"]] == [items["schedule"]]
    _missing_like(other, "update_schedule", {"schedule_id": items["schedule"], "changes": {"title": "x"}},
                  {"schedule_id": MISSING, "changes": {"title": "x"}})
    _missing_like(other, "delete_schedule", {"schedule_id": items["schedule"]}, {"schedule_id": MISSING})
    assert mcp.ok("get_schedule", {"schedule_id": items["schedule"]})["title"] == "회의"


# ============ 세션 종류 ============

@pytest.fixture
def sessions(monkeypatch, db):
    """도구가 연 세션의 종류(read_only)와 DB를 바꾸는 문을 기록한다"""
    from app.db.session import _session_manager

    record = {"kinds": [], "writes": []}
    original = _session_manager.get_session

    @contextmanager
    def recording(read_only: bool = False):
        record["kinds"].append(read_only)
        with original(read_only=read_only) as session:
            yield session

    def on_execute(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().split(" ", 1)[0].upper() in ("INSERT", "UPDATE", "DELETE"):
            record["writes"].append(statement)

    monkeypatch.setattr(_session_manager, "get_session", recording)
    event.listen(db, "before_cursor_execute", on_execute)
    yield record
    event.remove(db, "before_cursor_execute", on_execute)


@pytest.mark.parametrize("name", READ_TOOLS)
def test_읽기_도구는_쓰기_scope가_있어도_읽기_세션만_열고_DB를_바꾸지_않는다(mcp, shared_items, sessions, name):
    sessions["kinds"].clear()
    mcp.ok(name, sample_arguments(shared_items)[name])
    assert sessions["kinds"] and all(sessions["kinds"])
    assert sessions["writes"] == []


@pytest.mark.parametrize("name", WRITE_TOOLS)
def test_쓰기_도구는_쓰기_세션_하나만_연다(mcp, items, sessions, name):
    sessions["kinds"].clear()
    mcp.ok(name, sample_arguments(items)[name])
    # delete_meeting은 삭제를 커밋한 뒤 그 미팅의 게스트를 폐기하는 세션을 하나 더 연다 (REST와 같다)
    assert sessions["kinds"] == ([False, False] if name == "delete_meeting" else [False])


@pytest.mark.parametrize("name", sorted(TOOLS))
def test_도구_목록은_읽기와_파괴와_공개_여부를_도구마다_적는다(mcp, name):
    """readOnlyHint는 GET 경로의 도구에서만 참이고, destructiveHint는 읽기 도구와 만들기 도구에서 거짓이다.
    openWorldHint는 OPEN_WORLD_TOOLS에서만 참이다"""
    tools = {entry["name"]: entry for entry in mcp.post("tools/list").json()["result"]["tools"]}
    annotations = tools[name]["annotations"]
    assert annotations["readOnlyHint"] is (_tools(app)[name].method == "GET")
    assert annotations["openWorldHint"] is (name in OPEN_WORLD_TOOLS)
    assert annotations["destructiveHint"] is (_tools(app)[name].writes and not name.startswith("create_"))


@pytest.fixture
def mutating_read_tool():
    """GET 경로에서 할 일을 지우는 잘못된 REST 경로와 그 경로의 도구 (읽기 세션의 쓰기가 남지 않는지 보는 시험용)"""
    from fastapi import Depends

    from app.core.auth import get_current_user_synced
    from app.db.session import get_db_transactional
    from app.main import app

    ran = []

    def delete_on_get(todo_id: uuid.UUID, session: Session = Depends(get_db_transactional)):
        ran.append(todo_id)
        session.delete(session.get(Todo, todo_id))
        session.flush()
        return {"ok": True}

    path = "/v1/test-only/todos/{todo_id}"
    app.router.add_api_route(path, delete_on_get, methods=["GET"], dependencies=[Depends(get_current_user_synced)])
    TOOLS["delete_through_read_session"] = McpTool(
        name="delete_through_read_session", title="x", description="x", arguments={"todo_id": None},
        route=delete_on_get,
    )
    reset_tool_definitions()
    yield ran
    del TOOLS["delete_through_read_session"]
    app.router.routes.pop()
    reset_tool_definitions()


def test_읽기_세션으로_바꾼_것은_남지_않는다(mcp, items, db, mutating_read_tool):
    """SQLite는 요청 끝의 rollback, PostgreSQL은 READ ONLY 트랜잭션이 막는다"""
    mcp.result("delete_through_read_session", {"todo_id": items["todo"]})
    assert mutating_read_tool == [uuid.UUID(items["todo"])]
    with Session(db) as session:
        assert session.exec(select(Todo).where(Todo.id == uuid.UUID(items["todo"]))).first() is not None


def test_쓰기_도구를_가리지_못해도_쓰기_세션이_쓰기_scope를_확인한다(reader, items, db, monkeypatch):
    import app.mcp.server as server

    # reader는 2026-07-28 요청이라 /mcp는 헤더로 쓰기 도구 호출을 가린다
    monkeypatch.setattr(server, "called_tool_by_headers", lambda scope: None)
    refused = reader.error("delete_todo", {"todo_id": items["todo"]})
    assert refused == {"status_code": 403, "detail": "Insufficient scope"}
    with Session(db) as session:
        assert session.get(Todo, uuid.UUID(items["todo"])) is not None


def test_공개_범위_도구를_가리지_못해도_쓰기_세션이_공개_범위_scope를_확인한다(client, tokens, mcp, items, monkeypatch):
    import app.mcp.server as server

    monkeypatch.setattr(server, "called_tool_by_headers", lambda scope: None)
    before = _meeting_level(mcp, items)
    writer = Mcp(client, mcp_token(tokens, READ, WRITE))
    refused = writer.error("set_visibility", sample_arguments(items)["set_visibility"])
    assert refused == {"status_code": 403, "detail": "Insufficient scope"}
    assert _meeting_level(mcp, items) == before


def test_쓰기_도구를_가리지_못해도_공개_범위_scope로는_쓰기_세션이_열리지_않는다(client, tokens, items, db, monkeypatch):
    import app.mcp.server as server

    monkeypatch.setattr(server, "called_tool_by_headers", lambda scope: None)
    sharer = Mcp(client, mcp_token(tokens, READ, VISIBILITY))
    refused = sharer.error("delete_todo", {"todo_id": items["todo"]})
    assert refused == {"status_code": 403, "detail": "Insufficient scope"}
    with Session(db) as session:
        assert session.get(Todo, uuid.UUID(items["todo"])) is not None
