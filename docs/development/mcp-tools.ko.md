# MCP 도구 개발

MCP 서버의 코드 구조와 도구를 더하는 방법입니다. 주소, 인증, 도구 목록은 [MCP 서버 가이드](../guides/mcp.ko.md)에 있습니다.

## 1. 코드 구조

| 경로 | 내용 |
|------|------|
| `app/mcp/server.py` | `/mcp` 경로와 보호 리소스 메타데이터. 인증과 scope를 본 뒤 MCP SDK의 앱에 넘긴다 |
| `app/mcp/registry.py` | 도구 목록 `TOOLS`. `tools/list`는 이 순서로 낸다 |
| `app/mcp/common/tool.py` | 도구의 정의(`McpTool`)와 실행(`call_tool`) |
| `app/mcp/common/dto.py` | 여러 도구가 함께 받는 인자, `inputSchema` 만들기 |
| `app/mcp/common/page.py` | 목록 도구의 결과 모양 |
| `app/mcp/<도메인>/tools.py` | 도메인의 도구 |
| `app/mcp/<도메인>/dto.py` | 도메인 도구의 인자 모델 |
| `app/core/auth/mcp.py` | MCP 토큰 검증과 scope 확인 |

## 2. 도구 호출의 처리 순서

도구는 서비스를 직접 부르지 않습니다. 인자로 REST 요청을 만들어 같은 앱에 넘기고, 그 응답을 도구의 결과로 바꿉니다.

```mermaid
sequenceDiagram
    participant C as MCP 클라이언트
    participant E as McpEndpoint
    participant S as MCP SDK 앱
    participant T as call_tool
    participant R as REST 경로

    C->>E: POST /mcp (tools/call)
    E->>E: Origin, 토큰, scope 확인
    E->>S: 요청과 사용자
    S->>T: 도구 이름과 인자
    T->>T: 인자 모델로 검증
    T->>R: REST 요청 (앱 안에서, 사용자는 요청 상태로)
    R-->>T: 상태 코드와 본문
    T-->>S: 도구 결과 또는 isError 결과
    S-->>C: JSON-RPC 응답
```

- `McpEndpoint`가 거절한 요청은 HTTP `401`·`403`으로 끝나고 SDK 앱에 가지 않습니다.
- 인자 모델로 검증하지 못한 인자는 REST 요청 없이 `422` 도구 오류입니다.
- REST 요청은 미들웨어부터 다시 지나갑니다. 요청 한도, 계정 확인, 세션, 예외 처리는 그 REST 경로의 것입니다.
- REST 요청의 사용자는 `/mcp`에서 검증한 사용자입니다. 토큰은 넘기지 않습니다.
- `GET`이 아닌 도구 호출은 쓰기 세션을 받기 전에 쓰기 scope를 한 번 더 확인합니다.

## 3. 도구의 정의

도구 하나는 `McpTool` 하나입니다.

| 필드 | 내용 |
|------|------|
| `name`, `title`, `description` | MCP 클라이언트에 보이는 이름과 설명 |
| `arguments` | 인자 모델. `inputSchema`가 되고 인자를 검증한다 |
| `method`, `path` | 부르는 REST 경로 |
| `body` | 요청 본문이 되는 인자의 이름 |
| `local` | REST 요청에 넣지 않는 인자의 이름 |
| `result` | REST 응답을 도구의 결과로 바꾸는 함수. 기본은 응답 그대로 |
| `destructive`, `idempotent` | 쓰기 도구의 `destructiveHint`, `idempotentHint` |

인자는 다음 순서로 REST 요청의 자리를 찾습니다.

```mermaid
flowchart TD
    arg[인자] --> inpath{"path에 같은 이름의 자리가 있는가"}
    inpath -- 예 --> pathslot[경로의 자리]
    inpath -- 아니오 --> isbody{body인가}
    isbody -- 예 --> bodyslot[요청 본문]
    isbody -- 아니오 --> islocal{local인가}
    islocal -- 예 --> drop[REST 요청에 넣지 않음]
    islocal -- 아니오 --> query[쿼리 매개변수]
```

- 경로의 자리에 넣는 값은 퍼센트 인코딩합니다.
- 쿼리에는 `null`인 인자를 넣지 않습니다.
- 본문에는 보낸 필드만 넣습니다. `null`을 보낸 필드는 `null`로 들어갑니다.

`method`가 `GET`인 도구가 읽기 도구입니다. 그 밖의 도구는 읽기·쓰기 scope가 모두 있어야 실행됩니다.

## 4. 도구 추가

태그 그룹 목록 도구를 더하는 예입니다.

**1. 인자 모델** (`app/mcp/tag/dto.py`)

인자 이름은 REST 경로의 쿼리 매개변수, 경로 매개변수의 이름과 같게 씁니다. 본문은 REST의 DTO를 그대로 인자로 씁니다.

```python
class ListTagGroupsArgs(PageArgs):
    pass
```

**2. 도구** (`app/mcp/tag/tools.py`)

```python
TAG_TOOLS: tuple[McpTool, ...] = (
    McpTool(
        name="list_tag_groups",
        title="List tag groups",
        description="List the user's tag groups with their tags.",
        arguments=ListTagGroupsArgs,
        method="GET",
        path="/v1/tags/groups",
        local=PAGE_ARGUMENTS,
        result=page,
    ),
)
```

**3. 도구 목록** (`app/mcp/registry.py`)

새 도메인이면 `TOOLS`에 그 도메인의 도구를 더합니다.

**4. 테스트와 문서**

`tests/mcp/test_tools.py`에 도구의 결과가 REST와 같은지 시험을 더하고, [MCP 서버 가이드의 도구 표](../guides/mcp.ko.md#3-도구)에 도구와 인자를 적습니다.

### 이름과 설명

`name`, `title`, `description`과 인자의 `Field(description=...)`은 영어로 씁니다. MCP 클라이언트의 모델이 이 글을 읽고 도구를 고르고 인자를 채웁니다.

- `description`에는 도구가 하는 일과, 결과에서 다음 호출에 쓸 값을 적습니다.
- 인자 설명에는 형식과, 그 인자가 필요한 조건을 적습니다.
- 여러 도구가 함께 쓰는 설명은 상수 하나로 둡니다.

### 목록 도구

REST의 목록 경로는 전체를 한 번에 답합니다. 목록 도구는 `PageArgs`를 인자 모델에 더하고 `local=PAGE_ARGUMENTS`, `result=page`로 응답을 `limit`·`offset`으로 나눕니다.

### REST 경로가 바뀔 때

도구의 인자 모델은 REST 경로의 매개변수를 따로 적은 것입니다. REST 경로의 쿼리 매개변수 이름을 바꾸거나 더하면 그 경로를 부르는 도구의 인자 모델도 함께 고칩니다. REST는 모르는 쿼리 매개변수를 무시하므로, 이름이 어긋난 인자는 오류 없이 빠집니다.

## 5. 테스트

```bash
pytest tests/mcp/ tests/core/test_auth_mcp.py
```

| 파일 | 내용 |
|------|------|
| `tests/mcp/test_server.py` | 두 판의 요청, 프로토콜 오류, Origin, 메타데이터, 기능 꺼짐 |
| `tests/mcp/test_tools.py` | 도구의 결과와 입력 검증이 REST와 같은지 |
| `tests/mcp/test_rest_call.py` | 도구가 부르는 REST 요청의 사용자, REST 오류의 도구 오류 |
| `tests/mcp/test_permissions.py` | scope, 토큰 종류, 계정 상태, 리소스 주인, 세션 종류 |
| `tests/mcp/test_boundary.py` | 본문의 적는 방식과 상관없이 같은 판정 |
| `tests/mcp/test_rate_limit.py` | 요청 한도 |
| `tests/core/test_auth_mcp.py` | MCP 토큰 검증과 scope 확인 |

`tests/mcp/conftest.py`의 `Mcp`는 한 사용자의 MCP 클라이언트입니다. `mcp.ok(도구, 인자)`는 결과를, `mcp.error(도구, 인자)`는 도구 오류를 돌려줍니다.
