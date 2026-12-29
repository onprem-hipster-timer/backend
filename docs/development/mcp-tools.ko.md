# MCP 도구 개발

MCP 서버의 코드 구조와 도구를 더하는 방법입니다. 주소, 인증, 도구 목록은 [MCP 서버 가이드](../guides/mcp.ko.md)에 있습니다.

## 1. 코드 구조

| 경로 | 내용 |
|------|------|
| `app/mcp/server.py` | `/mcp` 경로와 보호 리소스 메타데이터. 인증과 scope를 본 뒤 MCP SDK의 앱에 넘긴다 |
| `app/mcp/registry.py` | 도구 목록 `TOOLS`. `tools/list`는 이 순서로 낸다 |
| `app/mcp/common/tool.py` | 도구의 정의 (`McpTool`) |
| `app/mcp/common/bind.py` | 도구를 앱에 맞추기 (`bind`, `BoundTool`) |
| `app/mcp/common/call.py` | 도구의 실행 (`call_tool`) |
| `app/mcp/common/result.py` | 도구의 결과 모양 (목록 나누기, `compact`, `full`, 오류) |
| `app/mcp/common/dto.py` | OpenAPI 문서의 스키마를 `inputSchema`로 바꾸기, 조회·목록 도구의 인자(`ReadArgs`, `PageArgs`), 함께 쓰는 설명 |
| `app/mcp/<도메인>/tools.py` | 도메인의 도구 |
| `app/core/auth/mcp.py` | MCP 토큰 검증과 scope 확인 |

## 2. 도구와 REST 경로

도구 하나는 REST 경로 하나를 부릅니다. `tools.py`에는 MCP 클라이언트에 보이는 것과 REST 경로의 함수만 적습니다. HTTP 메서드와 경로는 앱에 붙은 그 함수의 경로에서, 인자의 형식은 앱의 OpenAPI 문서(`app.openapi()`)에서 가져옵니다.

```mermaid
flowchart LR
    tools["tools.py<br/>이름, 설명<br/>인자 설명<br/>REST 경로의 함수, 힌트"]
    routes["앱의 경로<br/>HTTP 메서드<br/>경로"]
    openapi["OpenAPI 문서<br/>인자의 형식<br/>기본값, 필수 여부<br/>본문 스키마"]
    bound["앱에 맞춘 도구<br/>tools/list의 도구 정의<br/>부를 REST 요청"]
    tools --> bound
    routes --> bound
    openapi --> bound
```

앱에 맞춘 도구는 앱마다 처음 한 번 만듭니다. 다음에 맞지 않으면 이때 `ValueError`로 실패합니다.

- `route`의 함수는 앱에 한 번, 메서드 하나로 붙어 있어야 합니다.
- REST 경로의 경로·쿼리 매개변수와 본문은 빠짐없이 `arguments`에 있어야 합니다.
- `arguments`에는 REST 경로에 없는 이름이 있으면 안 됩니다.
- 경로 매개변수는 UUID이거나 문자열 enum이어야 합니다.

## 3. 도구 호출의 처리 순서

도구는 서비스를 직접 부르지 않습니다. 인자로 REST 요청을 만들어 같은 앱에 넘기고, 그 응답을 도구의 결과로 바꿉니다.

```mermaid
sequenceDiagram
    participant C as MCP 클라이언트
    participant E as McpEndpoint
    participant S as MCP SDK 앱
    participant T as call_tool
    participant R as REST 경로

    C->>E: POST /mcp (tools/call)
    Note over E: Origin, 토큰, scope 확인
    E->>S: 요청과 사용자
    S->>T: 도구 이름과 인자
    Note over T: 모르는 인자, 경로 인자,<br/>local 인자 확인
    T->>R: REST 요청
    R-->>T: 상태 코드와 본문
    T-->>S: 도구 결과
    S-->>E: JSON-RPC 응답
    E-->>C: JSON-RPC 응답
```

- `McpEndpoint`가 거절한 요청은 HTTP `401`·`403`으로 끝나고 SDK 앱에 가지 않습니다.
- `call_tool`은 모르는 인자, 경로 인자(UUID 또는 enum의 값 그대로), local 인자(`limit`, `offset`, `full`)만 확인합니다. 틀리면 REST 요청 없이 `422` 도구 오류입니다.
- 그 밖의 입력 검증은 REST 경로가 합니다. REST의 `422`가 그대로 도구 오류가 됩니다.
- REST 요청은 `httpx`의 `ASGITransport`로 앱에 넘깁니다. 미들웨어부터 다시 지나가므로 요청 한도, 계정 확인, 세션, 예외 처리는 그 REST 경로의 것입니다.
- REST 요청의 사용자는 `/mcp`에서 검증한 사용자입니다. 토큰은 넘기지 않습니다.
- `GET`이 아닌 도구 호출은 쓰기 세션을 받기 전에 그 도구의 scope를 한 번 더 확인합니다. `call_tool`이 도구의 scope를 REST 요청의 상태에 넣습니다.

### 쓰기 도구 호출의 판정

`McpEndpoint`는 읽기·쓰기·공개 범위 scope 중 하나라도 없는 토큰의 요청이 쓰기 도구를 부르는지 SDK 앱보다 먼저 봅니다.

| 요청 | 판정에 쓰는 것 |
|------|----------------|
| 2026-07-28 | `Mcp-Method`, `Mcp-Name` 헤더. SDK가 헤더와 본문이 다른 요청을 `400`으로 거절한다 |
| 그 전 판 | 요청 본문 |

## 4. 도구의 정의

도구 하나는 `McpTool` 하나입니다.

| 필드 | 내용 |
|------|------|
| `name`, `title`, `description` | MCP 클라이언트에 보이는 이름과 설명 |
| `arguments` | 인자 이름과 설명. 설명이 없는 인자는 `None` |
| `route` | 부르는 REST 경로의 함수 (`app/api/v1`) |
| `body` | 요청 본문이 되는 인자의 이름 |
| `body_input` | 본문 인자 중 MCP가 해석해 REST 본문의 필드를 채우는 DTO (`BodyInput`) |
| `shape` | 도구 결과(목록이면 항목 하나)를 줄이는 도메인의 규칙. 없으면 `compact`만 쓴다 |
| `extend` | 도구 결과(목록이면 항목 하나)에 더하는 도메인의 규칙. `full`이어도 쓴다 |
| `destructive`, `idempotent` | 쓰기 도구의 `destructiveHint`, `idempotentHint`. 읽기 도구는 `destructiveHint`가 늘 `false`이고 `idempotentHint`가 없다 |
| `open_world` | `openWorldHint`. 다른 사람에게 보이는 내용을 바꿀 수 있는 도구(공개 범위 바꾸기, 이미 공유했을 수 있는 항목 바꾸기, 미팅 참여와 응답)에 `True`를 적는다. 적지 않으면 `False`다 |
| `scope` | 쓰기 scope 대신 요구하는 scope의 설정 이름 (`"MCP_WRITE_SCOPE"`나 `"MCP_VISIBILITY_SCOPE"`, 다른 값이면 도구를 정의할 때 실패). 값은 부를 때 설정에서 읽는다 |
| `path_enums` | enum인 경로 인자가 받는 값을 그 enum 값의 일부로 줄인다 (예: `{"resource_type": ("schedule", "todo", "meeting")}`). `inputSchema`의 `enum`도 이 값이다. 비었거나 그 enum에 없는 값이면 도구 정의를 만들 때 실패한다 |

인자는 REST 요청의 다음 자리에 들어갑니다.

| 인자 | REST 요청의 자리 |
|------|------------------|
| REST 경로의 `{이름}`과 이름이 같은 인자 | 경로 |
| `body`에 적은 인자 | 요청 본문 |
| `limit`, `offset`, `full` (읽기 도구) | 넣지 않음 |
| 그 밖의 인자 | 쿼리 매개변수 |

`update_schedule`의 인자는 이렇게 나뉩니다.

```mermaid
flowchart LR
    subgraph args["도구의 인자"]
        id[schedule_id]
        start[instance_start]
        tz[timezone]
        changes[changes]
    end
    subgraph rest["PATCH /v1/schedules/{schedule_id}"]
        path[경로]
        query[쿼리 매개변수]
        body[요청 본문]
    end
    id --> path
    start --> query
    tz --> query
    changes --> body
```

REST 경로의 메서드가 `GET`인 도구가 읽기 도구입니다. 그 밖의 도구는 읽기 scope와 도구의 scope가 모두 있어야 실행됩니다. 도구의 scope는 `scope`에 적은 설정의 값이고, 적지 않으면 쓰기 scope입니다(`BoundTool.scope`).

## 5. 도구 추가

태그 그룹 목록 도구(`list_tag_groups`)를 예로 듭니다.

**1. 도구** (`app/mcp/tag/tools.py`)

```python
TAG_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_tag_groups",
        title="List tag groups",
        description=(
            "List the user's tag groups with their tags. Every tag belongs to a tag group. "
            "A tag's id goes in tag_ids of list_schedules and list_todos, a group's id in group_ids of list_schedules."
        ),
        arguments={},
        route=tags.read_tag_groups,
    ),
)
```

`arguments`에는 REST 경로의 경로·쿼리 매개변수와 본문 인자를 모두 적습니다. 이 경로는 매개변수가 없어 비어 있습니다.

**2. 도구 목록** (`app/mcp/registry.py`)

새 도메인이면 `TOOLS`에 그 도메인의 도구를 더합니다.

**3. 도구 목록의 기준 파일** (`tests/mcp/tools_list.json`)

`tools/list`의 결과를 이 파일에 고정해 둡니다. 도구를 더하거나 바꾸면 테스트가 실패하므로, 달라진 내용을 확인하고 파일을 고칩니다.

**4. 테스트와 문서**

`tests/mcp/test_tools.py`에 도구의 결과가 REST와 같은지 시험을 더하고, [MCP 서버 가이드의 도구 표](../guides/mcp.ko.md#3-도구)에 도구와 인자를 적습니다.

### 이름과 설명

`name`, `title`, `description`과 `arguments`의 설명은 영어로 씁니다. MCP 클라이언트의 모델이 이 글을 읽고 도구를 고르고 인자를 채웁니다.

- `description`에는 도구가 하는 일과, 결과에서 다음 호출에 쓸 값을 적습니다.
- 인자 설명에는 형식과, 그 인자가 필요한 조건을 적습니다.
- 여러 도구가 함께 쓰는 설명은 상수 하나로 둡니다.

REST 경로에 적은 매개변수 설명은 도구에 나가지 않습니다. 본문 DTO의 필드 설명은 그대로 나갑니다.

### 본문을 채우는 도구

REST에 없는 입력을 받아 REST 본문의 필드를 채우려면 `BodyInput`(`app/mcp/common/dto.py`)을 상속한 DTO를 `body_input`에 적습니다. 예는 일정의 `all_day`(`app/mcp/schedule/dto.py`)입니다.

| 자리 | 하는 일 |
|------|---------|
| DTO의 필드와 검증기 | MCP가 해석하는 입력과 그 검증. 본문 전체로 검증하고, 검증 context의 `timezone`은 도구의 `timezone` 인자 |
| `MCP_FIELDS` | REST에 없는 필드. `inputSchema`의 본문에 더하고, REST 본문에서는 뺀다 |
| `FILLS` | `fill()`이 채울 수 있는 필드. `inputSchema`에서 필수가 아니다 |
| `fill()` | REST 본문에 채울 필드. 계산은 그 도메인의 `service.py`에 둔다 |

DTO의 검증 오류는 본문 인자 이름 아래 위치의 `422`이고, 도메인 예외는 REST처럼 그 `status_code`와 `detail`의 도구 오류입니다. 그 밖의 필드는 그대로 REST 경로가 검증합니다.

### 목록 도구

REST의 목록 경로는 전체를 한 번에 답합니다. 목록을 답하는 `GET` 경로의 도구는 `limit`, `offset`을 받고, 응답을 그만큼 나눠 답합니다.

`limit`, `offset`, `full`은 도구를 앱에 맞출 때 경로의 메서드와 응답 스키마로 붙습니다(`ReadArgs`, `PageArgs`). `tools.py`에는 적지 않습니다.

### 결과 모양

도구의 결과는 `output`(`app/mcp/common/result.py`) 한 곳에서 만듭니다. 목록을 나누고, 결과(목록이면 항목마다)에 도구의 `extend`, `shape`, `compact`를 이 순서로 씁니다.

같은 파일의 `compact`는 안쪽 객체까지 값이 `null`인 키, `DROPPED`의 키(`created_at`, `updated_at`), 자기 것(`is_shared`가 `false`)의 `owner_id`, `is_shared`를 뺍니다.

읽기 도구의 `full`이 `true`면 `shape`와 `compact`를 쓰지 않습니다. 목록은 나누고 `extend`만 씁니다.

도메인은 `shape`에 줄이는 규칙만 둡니다. 할 일(`app/mcp/todo/service.py`)은 딸린 일정을 `id`, `start_time`, `end_time`으로 줄입니다.

`extend`에는 REST 응답에 없는 값을 더하는 규칙만 둡니다. 미팅(`app/mcp/meeting/service.py`)은 `MCP_APP_URL`이 있으면 공유 링크 `url`을 더합니다. 테스트는 `tests/mcp/test_meeting.py`에 있습니다.

결과 모양의 테스트는 `tests/mcp/test_results.py`에 있습니다.

### REST 경로가 바뀔 때

도구가 부르는 REST 경로가 바뀌면 다음에서 실패합니다. 경로나 메서드만 바뀌면 고칠 곳이 없습니다.

| 바뀐 것 | 실패하는 곳 | 고칠 곳 |
|---------|-------------|---------|
| 함수 이름이 바뀌거나 없어짐 | `tools.py`의 import | `tools.py`의 `route` |
| 매개변수가 생기거나 없어지거나 이름이 바뀜 | 앱에 맞춘 도구 만들기 (`ValueError`) | `tools.py`의 `arguments` |
| 형식, 기본값, 필수 여부, 본문 필드 | `tests/mcp/tools_list.json`과의 비교 | `tests/mcp/tools_list.json` |

## 6. 테스트

```bash
pytest tests/mcp/ tests/core/test_auth_mcp.py
```

| 파일 | 내용 |
|------|------|
| `tests/mcp/test_server.py` | 두 판의 요청, 프로토콜 오류, Origin, 메타데이터, 기능 꺼짐, 도구 목록과 기준 파일의 비교 |
| `tests/mcp/test_tools.py` | 도구의 결과와 입력 검증이 REST와 같은지 |
| `tests/mcp/test_results.py` | 도구의 결과 모양 |
| `tests/mcp/test_visibility.py` | 공개 범위 도구, enum 경로 인자의 확인 |
| `tests/mcp/test_rest_call.py` | 도구가 부르는 REST 요청의 사용자와 헤더, 경로 인자, REST 오류의 도구 오류 |
| `tests/mcp/test_permissions.py` | scope, 토큰 종류, 계정 상태, 리소스 주인, 세션 종류 |
| `tests/mcp/test_boundary.py` | 헤더와 본문의 적는 방식과 상관없이 같은 판정 |
| `tests/mcp/test_rate_limit.py` | 요청 한도 |
| `tests/core/test_auth_mcp.py` | MCP 토큰 검증과 scope 확인 |

`tests/mcp/conftest.py`의 `Mcp`는 한 사용자의 MCP 클라이언트입니다. `mcp.ok(도구, 인자)`는 결과를, `mcp.error(도구, 인자)`는 도구 오류를 돌려줍니다.
