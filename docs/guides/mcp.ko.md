# MCP 서버

backend는 MCP(Model Context Protocol) 서버로도 동작합니다. MCP 클라이언트(Claude, ChatGPT, VS Code 등)는 로그인한 사용자의 일정, 할 일, 미팅을 읽고 바꿀 수 있습니다.

MCP 서버는 리소스 서버입니다. 토큰은 인증 서버가 발급하고, backend는 요청마다 토큰을 직접 검증합니다.

```mermaid
flowchart LR
    client[MCP 클라이언트]
    auth[인증 서버]
    subgraph backend
        mcp["/mcp"]
        rest["/v1 REST 경로"]
    end
    client -- "토큰 발급" --> auth
    client -- "도구 호출 (MCP 토큰)" --> mcp
    mcp -- "도구마다 REST 경로 하나" --> rest
```

---

## 1. 주소와 설정

| 환경 변수 | 기본값 | 설명 |
|-----------|--------|------|
| `MCP_RESOURCE` | - | MCP 서버의 공개 주소(resource). 비우면 MCP 서버를 쓰지 않는다 |
| `MCP_READ_SCOPE` | `mcp:read` | 모든 MCP 요청에 필요한 scope |
| `MCP_WRITE_SCOPE` | `mcp:write` | 데이터를 바꾸는 도구에 더 필요한 scope |
| `MCP_VISIBILITY_SCOPE` | `mcp:visibility` | `set_visibility`에 쓰기 scope 대신 필요한 scope |
| `MCP_APP_URL` | - | 앱의 주소. 미팅 도구 결과의 공유 링크(`url`)와 계정 상태 도구 오류의 `hint`에 넣는다([미팅의 공유 링크](#미팅의-공유-링크), [권한](#4-권한)) |
| `MCP_CONNECTED_APPS_URL` | - | 사용자가 연결된 앱의 연결을 끊는 화면의 주소. scope가 모자란 `403`의 설명에 넣는다([권한](#4-권한)) |

`MCP_RESOURCE`는 MCP 클라이언트가 접속하는 주소 그대로입니다. 클라이언트는 이 값을 토큰 요청의 `resource`로 보내고, 인증 서버는 그 값을 토큰의 `aud`에 넣습니다.

backend는 토큰의 `aud`와 `MCP_RESOURCE`를 글자 그대로 비교합니다. 그래서 `MCP_RESOURCE`는 끝에 `/`를 붙이지 않고, 쿼리와 fragment 없이 씁니다(MCP 명세의 canonical URI 권고). 이 규칙에 맞지 않으면 backend가 기동하지 않습니다.

`MCP_RESOURCE`가 비어 있으면 MCP 엔드포인트와 메타데이터 경로는 `404`이고, 그 밖의 동작은 바뀌지 않습니다.

scope 이름과 토큰 구분 규칙은 [인증 가이드의 MCP 토큰](auth.ko.md#mcp-토큰)에 있습니다.

### backend의 경로

| 경로 | 내용 |
|------|------|
| `POST /mcp` | MCP 엔드포인트 (Streamable HTTP) |
| `GET /.well-known/oauth-protected-resource/mcp` | 보호 리소스 메타데이터 (RFC 9728). 인증 없음 |

backend는 공개 주소를 요청의 `Host`나 경로에서 만들지 않고 `MCP_RESOURCE`에서만 만듭니다.

### 앞단 없이 backend 주소로 여는 배포

`MCP_RESOURCE`에 backend의 MCP 엔드포인트 주소를 넣습니다.

```bash
MCP_RESOURCE=https://api.example.com/mcp
```

메타데이터 주소는 `https://api.example.com/.well-known/oauth-protected-resource/mcp`이고, backend의 경로와 같습니다.

### 경로 없는 공개 주소로 여는 배포

`MCP_RESOURCE`에 경로 없는 주소를 넣고, 앞단(프록시, edge worker 등)이 그 주소의 경로를 backend 경로로 넘깁니다.

```bash
MCP_RESOURCE=https://mcp.example.com
```

앞단이 넘길 경로는 둘입니다.

- `https://mcp.example.com` (`POST`) → backend `/mcp`
- `https://mcp.example.com/.well-known/oauth-protected-resource` → backend `/.well-known/oauth-protected-resource/mcp`

`ORIGIN_VERIFY_HEADER`를 쓰면 앞단은 두 경로 모두에 그 헤더를 붙입니다.

---

## 2. 인증 서버를 찾는 방법

MCP 클라이언트는 `MCP_RESOURCE` 주소만 알면 됩니다. 인증 서버와 필요한 scope는 backend의 답에서 찾습니다.

```mermaid
sequenceDiagram
    participant A as 인증 서버
    participant C as MCP 클라이언트
    participant B as backend

    C->>B: POST /mcp (토큰 없음)
    B-->>C: 401, 메타데이터 주소
    C->>B: GET 메타데이터
    B-->>C: 인증 서버 주소, scope
    C->>A: 토큰 요청 (resource는 MCP_RESOURCE)
    A-->>C: MCP 토큰 (aud는 MCP_RESOURCE)
    C->>B: POST /mcp (MCP 토큰)
    B-->>C: 결과
```

토큰 없이 온 요청에 backend는 `401`과 메타데이터 주소를 답합니다. 메타데이터 주소는 `MCP_RESOURCE`의 호스트와 경로 사이에 `/.well-known/oauth-protected-resource`를 넣은 주소입니다(RFC 9728 3.1).

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Bearer scope="mcp:read mcp:write mcp:visibility", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
```

검증하지 못한 토큰에는 같은 헤더에 `error="invalid_token"`을 더해 답합니다.

메타데이터 문서는 다음과 같습니다. `authorization_servers`는 `OIDC_ISSUER_URL`입니다.

```json
{
  "resource": "https://mcp.example.com",
  "authorization_servers": ["https://auth.example.com/"],
  "scopes_supported": ["mcp:read", "mcp:write", "mcp:visibility"],
  "bearer_methods_supported": ["header"]
}
```

클라이언트는 이 문서의 인증 서버에서 토큰을 받습니다. 클라이언트 등록, 승인 화면, `resource` 처리는 [인증 서버 문서](https://onprem-hipster-timer.github.io/auth/)에 있습니다.

---

## 3. 도구

| 도구 | 하는 일 | 필요한 scope | 같은 REST 경로 |
|------|---------|--------------|----------------|
| `list_schedules` | 기간과 겹치는 일정 목록. 반복 일정은 회차로 펼친다 | 읽기 | `GET /v1/schedules` |
| `get_schedule` | 일정 하나, 또는 반복 일정의 회차 하나 | 읽기 | `GET /v1/schedules/{id}` |
| `create_schedule` | 일정 만들기 | 읽기·쓰기 | `POST /v1/schedules` |
| `update_schedule` | 일정이나 회차 하나 바꾸기 | 읽기·쓰기 | `PATCH /v1/schedules/{id}` |
| `delete_schedule` | 일정이나 회차 하나 지우기 | 읽기·쓰기 | `DELETE /v1/schedules/{id}` |
| `list_todos` | 할 일 목록 | 읽기 | `GET /v1/todos` |
| `get_todo` | 할 일 하나 | 읽기 | `GET /v1/todos/{id}` |
| `create_todo` | 할 일 만들기 | 읽기·쓰기 | `POST /v1/todos` |
| `update_todo` | 할 일 바꾸기. 완료는 `status`를 `DONE`으로 바꾼다 | 읽기·쓰기 | `PATCH /v1/todos/{id}` |
| `delete_todo` | 할 일 지우기 | 읽기·쓰기 | `DELETE /v1/todos/{id}` |
| `list_todo_groups` | 있는 할 일 그룹 목록. 기본 그룹이 먼저다. 기본 그룹을 만들지 않는다 | 읽기 | `GET /v1/todos/groups` |
| `create_todo_group` | 할 일 그룹 만들기 | 읽기·쓰기 | `POST /v1/todos/groups` |
| `list_meetings` | 내가 만든 미팅 목록 | 읽기 | `GET /v1/meetings` |
| `get_meeting` | 볼 수 있는 미팅 하나 | 읽기 | `GET /v1/meetings/{id}` |
| `create_meeting` | 미팅 만들기 | 읽기·쓰기 | `POST /v1/meetings` |
| `update_meeting` | 내 미팅 바꾸기 | 읽기·쓰기 | `PATCH /v1/meetings/{id}` |
| `delete_meeting` | 내 미팅 지우기 | 읽기·쓰기 | `DELETE /v1/meetings/{id}` |
| `join_meeting` | 볼 수 있는 미팅에 참여자로 참여. 이미 참여했으면 그 참여자의 이름만 바꾼다 | 읽기·쓰기 | `POST /v1/meetings/{id}/participate` |
| `set_meeting_availability` | 내 참여자의 가능 시간을 보낸 목록으로 모두 바꾸기 | 읽기·쓰기 | `PUT /v1/meetings/{id}/availability` |
| `get_meeting_availability` | 참여자마다의 가능 시간 | 읽기 | `GET /v1/meetings/{id}/availability` |
| `get_meeting_result` | 칸마다 가능·불가능한 참여자 수 | 읽기 | `GET /v1/meetings/{id}/result` |
| `list_tag_groups` | 태그 그룹 목록. 그룹마다 그 그룹의 태그를 담는다 | 읽기 | `GET /v1/tags/groups` |
| `get_visibility` | 내 일정, 할 일, 미팅의 공개 범위 | 읽기 | `GET /v1/visibility/{resource_type}/{id}` |
| `set_visibility` | 내 일정, 할 일, 미팅의 공개 범위 바꾸기 | 읽기·공개 범위 | `PATCH /v1/visibility/{resource_type}/{id}` |

도구는 표의 REST 경로를 backend 안에서 부르고, 그 응답을 줄여 답합니다([도구의 결과](#도구의-결과)). 인증, 계정 확인, 입력 검증, 오류, 요청 한도는 그 REST 경로와 같습니다.

`GET` 경로를 부르는 도구가 읽기 도구입니다. 도구 목록의 `readOnlyHint`는 읽기 도구에서 `true`입니다. 바꾸기·지우기 도구는 `destructiveHint`가 `true`입니다.

PostgreSQL에서 읽기 도구는 READ ONLY 트랜잭션으로 읽습니다.

### 도구의 인자

REST의 경로·쿼리 매개변수는 도구의 인자이고, 요청 본문은 `schedule`, `todo`, `group`, `meeting`, `participant`, `time_slots`, `changes` 인자입니다. 굵은 인자는 필수입니다.

| 도구 | 인자 |
|------|------|
| `list_schedules` | **`start_date`**, **`end_date`**, `scope`, `tag_ids`, `group_ids`, `title`, `timezone`, `limit`, `offset`, `full` |
| `get_schedule` | **`schedule_id`**, `instance_start`, `timezone`, `full` |
| `create_schedule` | **`schedule`**, `timezone` |
| `update_schedule` | **`schedule_id`**, **`changes`**, `instance_start`, `timezone` |
| `delete_schedule` | **`schedule_id`**, `instance_start`, `source_todo_policy`, `linked_timer_policy` |
| `list_todos` | `scope`, `tag_ids`, `todo_group_ids`, `status`, `deadline_start`, `deadline_end`, `timezone`, `limit`, `offset`, `full` |
| `get_todo` | **`todo_id`**, `timezone`, `full` |
| `create_todo` | **`todo`**, `timezone` |
| `update_todo` | **`todo_id`**, **`changes`**, `timezone` |
| `delete_todo` | **`todo_id`**, `linked_schedule_policy`, `linked_timer_policy` |
| `list_todo_groups` | `limit`, `offset`, `full` |
| `create_todo_group` | **`group`** |
| `list_meetings` | `timezone`, `limit`, `offset`, `full` |
| `get_meeting` | **`meeting_id`**, `timezone`, `full` |
| `create_meeting` | **`meeting`**, `timezone` |
| `update_meeting` | **`meeting_id`**, **`changes`**, `timezone` |
| `delete_meeting` | **`meeting_id`** |
| `join_meeting` | **`meeting_id`**, **`participant`**, `timezone` |
| `set_meeting_availability` | **`meeting_id`**, **`participant_id`**, **`time_slots`**, `timezone` |
| `get_meeting_availability` | **`meeting_id`**, `timezone`, `limit`, `offset`, `full` |
| `get_meeting_result` | **`meeting_id`**, `timezone`, `full` |
| `list_tag_groups` | `limit`, `offset`, `full` |
| `get_visibility` | **`resource_type`**, **`resource_id`**, `full` |
| `set_visibility` | **`resource_type`**, **`resource_id`**, **`changes`** |

`schedule`, `todo`, `group`, `meeting`, `participant`, `time_slots`, `changes`의 필드는 같은 REST 경로의 요청 본문과 같습니다([일정](schedule.ko.md), [할 일](todo.ko.md), [미팅](meeting.ko.md)). `changes`에는 바꿀 필드만 넣습니다.

인자마다의 형식과 설명은 도구 목록(`tools/list`)의 `inputSchema`에 있습니다.

`list_schedules`와 `list_todos`의 `tag_ids`, `list_schedules`의 `group_ids`는 `list_tag_groups`가 주는 태그와 태그 그룹의 id입니다. `list_todos`의 `todo_group_ids`는 `list_todo_groups`가 주는 id입니다. 태그는 모두 어느 태그 그룹에 속합니다.

`list_schedules`의 `title`은 제목의 PostgreSQL 정규식입니다([일정 가이드](schedule.ko.md#제목으로-찾기)).

도구 목록에 없는 인자나 본문 필드를 보내면 도구를 실행하지 않고 `422` 도구 오류로 답합니다. `schedule_id`, `todo_id`, `meeting_id`, `participant_id`, `resource_id`는 UUID이고, `resource_type`은 `schedule`, `todo`, `meeting` 중 하나 그대로입니다. `participant_id`는 `join_meeting`이 주는 내 참여자의 id입니다.

시각은 ISO 8601입니다. 결과의 시각은 UTC이고, `timezone` 인자를 주면 그 시간대로 답합니다.

### 종일 일정

`create_schedule`의 `schedule`과 `update_schedule`의 `changes`는 `all_day`(`start_date`, `end_date`)를 받습니다. 주면 `start_date`의 00:00부터 `end_date`의 23:59까지를 `timezone` 인자의 시각으로 채웁니다. 앱이 종일 일정으로 보여 주는 시각과 같습니다.

`end_date`를 빼면 하루짜리 일정입니다.

`all_day`를 주면 `timezone`이 필수이고, `start_time`과 `end_time`은 함께 보낼 수 없습니다. 어기거나 `end_date`가 `start_date`보다 빠르면 `422`, `timezone`이 틀리면 REST와 같은 `400` 도구 오류로 답합니다.

```json
{"schedule": {"title": "크리스마스", "all_day": {"start_date": "2026-12-25"}}, "timezone": "Asia/Seoul"}
```

### 미팅 방식별 기본값

`create_meeting`의 `meeting`과 `update_meeting`의 `changes`는 `mode`가 `daily`나 `weekly`면 그 방식이 정하는 값을 채웁니다.

| `mode` | 채우는 값 |
|--------|-----------|
| `daily` | `start_time`, `end_time`을 `00:00`(하루 전체)으로 |
| `weekly` | `start_time`, `end_time`을 `00:00`으로, `end_date`를 `start_date`의 6일 뒤로 |
| `hourly` | 채우지 않음 |

채우는 값을 함께 보내거나 `weekly`에 `start_date`가 없으면 `422` 도구 오류로 답합니다. `update_meeting`은 `changes`에 `mode`가 있을 때만 채우므로, `weekly`로 바꿀 때는 `start_date`도 함께 보냅니다. 그 밖의 검증은 REST 경로가 합니다.

```json
{"meeting": {"title": "주간 회의", "mode": "weekly", "start_date": "2026-12-14", "timezone": "Asia/Seoul"}}
```

### 공개 범위

`set_visibility`는 내 일정, 할 일, 미팅 하나의 공개 범위를 바꿉니다. `changes`의 필드는 같은 REST 경로(`PATCH`)의 요청 본문과 같고, 준 필드만 바뀝니다([접근권한](visibility.ko.md#patch--접근권한-부분-변경)).

| 필드 | 쓰는 레벨 |
|------|-----------|
| `level` | 모든 레벨. 없으면 지금 레벨을 유지 |
| `add_user_ids`, `remove_user_ids` | `selected` |
| `add_emails`, `remove_emails`, `add_domains`, `remove_domains` | `allowed_emails` |

이미 공유한 대상은 `remove_*`로 빼지 않으면 남습니다. `level`을 다른 레벨로 바꾸면 이전 레벨의 목록은 지워집니다. 바뀐 레벨이 쓰지 않는 목록을 주면 `422` 도구 오류이고 아무것도 바뀌지 않습니다.

`get_visibility`는 지금 레벨과 공유한 사용자 ID, 이메일, 도메인을 답합니다. 공개 범위를 정한 적 없는 내 항목은 비공개이고, 없는 항목과 같은 `404`입니다(REST `GET`과 같음).

두 도구 모두 반복 일정은 회차의 `parent_id`를 `resource_id`로 줍니다. 공개 범위는 반복 일정 전체에 적용되고, 회차 하나만 따로 정할 수는 없습니다. 회차의 `id`를 주면 없는 일정과 같은 `404`입니다.

`set_visibility`의 도구 설명은 사용 범위를 사용자가 명시적으로 요청한 변경으로 한정합니다.

`set_visibility`에는 쓰기 scope 대신 공개 범위 scope(`MCP_VISIBILITY_SCOPE`)가 필요합니다. 쓰기 scope로는 공개 범위를 바꾸지 못하고, 공개 범위 scope로는 다른 쓰기 도구를 부르지 못합니다.

MCP로 만든 미팅은 비공개로 시작합니다. 다른 사람이 미팅의 `url`을 열려면 공개 범위를 바꿔야 합니다.

게스트를 받으려면 `set_visibility`로 미팅을 `public`으로 바꾼 뒤 `update_meeting`으로 `allow_guests`를 `true`로 바꿉니다. 공개 범위가 `public`이 아니면 `allow_guests`를 켤 수 없습니다.

```json
{"resource_type": "meeting", "resource_id": "8f0c2d4e-5b1a-4c3e-9a7f-2e6d1b0c9a84", "changes": {"level": "public"}}
```

이메일로 공유한 미팅에 한 사람을 더할 때는 더할 이메일만 줍니다.

```json
{"resource_type": "meeting", "resource_id": "8f0c2d4e-5b1a-4c3e-9a7f-2e6d1b0c9a84", "changes": {"add_emails": ["new@partner.com"]}}
```

### 도구의 결과

도구의 결과는 REST 응답에서 다음을 뺀 것입니다. REST 응답은 그대로입니다.

| 빼는 것 | 도구 |
|---------|------|
| 값이 `null`인 키 (안쪽 객체까지) | 모든 도구 |
| 자기 것(`is_shared`가 `false`)의 `owner_id`, `is_shared` | 모든 도구 |
| 할 일에 딸린 일정(`schedules`)의 `id`, `start_time`, `end_time` 밖의 필드 | 할 일 도구 |
| `created_at`, `updated_at` (안쪽 객체까지) | 모든 도구 |

다른 사람이 공유한 일정과 할 일에는 `owner_id`와 `is_shared: true`가 있습니다. `visibility_level`은 값이 있으면 남습니다.

조회·목록 도구에 `full: true`를 주면 REST 응답을 그대로 받습니다. 사용자가 항목을 언제 만들었거나 마지막으로 바꿨는지처럼 기본 결과에서 빠진 것을 물을 때만 씁니다. 목록 도구는 겉(`items`, `total`, `next_offset`)과 `limit`·`offset`이 같고, 항목만 그대로입니다.

쓰기 도구는 `full`을 받지 않습니다. 보내면 모르는 인자의 `422`입니다.

### 미팅의 공유 링크

`MCP_APP_URL`이 있으면 미팅 도구(`create_meeting`, `get_meeting`, `update_meeting`, `list_meetings`의 항목마다)의 결과에 `url`이 더해집니다. 에이전트가 참여자에게 전할 링크입니다.

`url`은 `<MCP_APP_URL>/meetings/<미팅 id>`이고, 앱의 공유 버튼이 복사하는 링크와 같습니다. `MCP_APP_URL` 끝의 `/`는 겹치지 않습니다.

`full: true`여도 `url`은 있습니다. `MCP_APP_URL`이 비어 있으면 `url`이 없습니다. REST 응답과 `delete_meeting`의 결과에는 없습니다.

```json
{"id": "8f0c2d4e-5b1a-4c3e-9a7f-2e6d1b0c9a84", "title": "주간 회의", "mode": "weekly", "url": "https://app.example.com/meetings/8f0c2d4e-5b1a-4c3e-9a7f-2e6d1b0c9a84"}
```

### 목록 도구의 결과

목록 도구는 `limit`(기본 50, 최대 200)과 `offset`으로 나눠 답합니다. 결과의 `next_offset`이 `null`이 아니면 그 값을 `offset`으로 보내 다음 부분을 받습니다. 마지막 부분의 `next_offset`은 빠지지 않고 `null`입니다.

```json
{"items": [], "total": 0, "next_offset": null}
```

### 호출 예

기간의 일정을 서울 시간으로 받는 `tools/call`의 `params`입니다.

```json
{
  "name": "list_schedules",
  "arguments": {
    "start_date": "2026-12-01T00:00:00+09:00",
    "end_date": "2026-12-08T00:00:00+09:00",
    "timezone": "Asia/Seoul"
  }
}
```

반복 일정의 회차 하나만 바꿀 때는 목록에서 받은 회차의 `parent_id`를 `schedule_id`로, `instance_start`를 그대로 보냅니다.

```json
{
  "name": "update_schedule",
  "arguments": {
    "schedule_id": "<회차의 parent_id>",
    "instance_start": "<회차의 instance_start>",
    "changes": {"title": "주간 회의 (장소 변경)"}
  }
}
```

---

## 4. 권한

읽기 scope만 있는 토큰은 목록과 조회 도구만 씁니다. 쓰기 도구를 부르면 backend는 도구를 실행하기 전에 `403`으로 답하고 필요한 scope를 모두 알립니다(RFC 6750 3.1).

```http
HTTP/1.1 403 Forbidden
WWW-Authenticate: Bearer error="insufficient_scope", scope="mcp:read mcp:write", error_description="<설명>", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"

{"detail": "<설명>"}
```

`error_description`과 `detail`은 같은 영어 설명입니다. scope를 다시 요청하지 않는 클라이언트의 사용자도 해결 방법을 알 수 있도록, 토큰에 없는 권한과 그 권한을 켜서 다시 연결하는 방법을 적습니다.

```text
This connection was approved without write permission. Permissions are chosen when the connection is approved and cannot be changed afterwards. The user can disconnect it at https://account.example.com/connections and turn on write permission on the approval screen when connecting again. A token issued earlier stays valid until it expires, so if this error continues after that, disconnecting this server in this app and connecting again clears it.
```

연결을 끊는 화면의 주소는 `MCP_CONNECTED_APPS_URL`이고, 비어 있으면 주소 없이 설명합니다.

읽기 권한만 없으면 권한을 켜라는 말 없이 다시 연결하는 방법만 적습니다. 읽기 권한은 승인하면 늘 있기 때문입니다.

공개 범위 scope가 없는 토큰으로 `set_visibility`를 부르면 같은 `403`에 `scope="mcp:read mcp:visibility"`를 담아 답합니다.

도구 목록(`tools/list`)에는 토큰의 scope와 상관없이 모든 도구가 있습니다.

다른 사람의 일정, 할 일, 미팅은 없는 것과 같은 오류입니다. 공유받은 일정과 할 일은 목록과 조회 도구로 볼 수만 있고, 다른 사람의 미팅은 공개 범위가 허락하면 `get_meeting`으로 볼 수만 있습니다([접근권한](visibility.ko.md)).

계정 확인은 도구가 부르는 REST 경로의 확인 그대로이고, 거절하면 도구 오류로 답합니다. 이 도구 오류에는 `status_code`, `detail` 옆에 에이전트가 사용자에게 전할 `hint`가 있습니다.

| 계정 | 도구 오류 | `hint` |
|------|-----------|--------|
| 파기한 계정 | `401` `account_deleted` | 계정이 지워져 쓸 수 없다 |
| 탈퇴를 신청한 계정 | `423` `account_deletion_pending` | 앱을 열어 탈퇴를 취소하도록 안내 |
| 현재 약관에 동의하지 않은 계정 (`CONSENT_ENFORCED`) | `428` `consent_required` | 앱을 열어 로그인하고 약관에 동의한 뒤 다시 시도하도록 안내. 다시 연결해도 풀리지 않는다 |

`MCP_APP_URL`이 있으면 `423`과 `428`의 `hint`에 그 주소가 들어갑니다.

```json
{"status_code": 428, "detail": "consent_required", "hint": "The user has not agreed to the current terms. Ask them to open the app at https://app.example.com, sign in and agree to the terms, then try again. Reconnecting does not help."}
```

약관 동의와 탈퇴 취소는 앱에서만 합니다. 로그인하면 앱이 동의 화면을 보여 줍니다.

MCP 요청은 표시 프로필을 만들거나 고치지 않습니다. 앱을 쓴 적 없는 회원은 약관에 동의하지 않은 회원이므로, `CONSENT_ENFORCED`이면 앱에서 동의한 뒤에 씁니다.

앱의 토큰(`aud`에 `MCP_RESOURCE`가 없는 토큰)은 `401`, 게스트 토큰은 `403`입니다.

---

## 5. 오류

오류는 답하는 층에 따라 모양이 다릅니다.

| 오류 | 답 |
|------|-----|
| 토큰이 없거나 검증하지 못함 | HTTP `401`과 `WWW-Authenticate` |
| scope 부족, 게스트 토큰 | HTTP `403`과 `WWW-Authenticate` |
| 모르는 도구 | JSON-RPC 오류 `-32602` (HTTP `400`) |
| 모르는 메서드 | JSON-RPC 오류 `-32601` (HTTP `404`) |
| `Mcp-Method`·`Mcp-Name` 헤더가 본문과 다름 (2026-07-28) | JSON-RPC 오류 `-32020` (HTTP `400`) |
| 도구의 입력 검증, REST 경로의 오류 | `isError: true`인 도구 결과 |

도구 결과의 오류는 도구가 부른 REST 경로의 상태 코드와 내용(`detail`, 도메인 오류는 `message`)입니다. 계정 상태 오류에는 `hint`가 더 있습니다([권한](#4-권한)).

```json
{"status_code": 404, "detail": "Todo not found"}
```

입력 검증 오류는 `status_code`가 `422`이고 `detail`은 검증 오류 목록입니다. 모르는 인자는 `loc`에 그 위치가 들어갑니다.

```json
{"status_code": 422, "detail": [{"type": "extra_forbidden", "loc": ["todo", "color"], "msg": "Extra inputs are not permitted"}]}
```

---

## 6. 프로토콜

MCP 명세 2026-07-28을 따르고, 그 전 판(`initialize` 핸드셰이크)의 클라이언트도 받습니다.

backend는 요청 사이에 상태를 남기지 않습니다. 세션 id를 만들지 않고, 응답은 JSON 한 개입니다. 인스턴스 여럿에 나눠 보내도 됩니다.

- `POST`가 아닌 요청은 `405`입니다.
- `Origin` 헤더가 있고 `CORS_ALLOWED_ORIGINS`에 없으면 `403`입니다.
- `Host` 헤더로는 거절하지 않습니다. 앞단이 backend 자신의 주소로 넘겨도 됩니다.
- 본문이 4 MiB를 넘으면 `413`입니다.
- 변경 알림 구독(`subscriptions/listen`)과 리소스·프롬프트는 없습니다.

---

## 7. 요청 한도

`/mcp`는 MCP 토큰의 사용자마다 분당 60개입니다. 토큰이 MCP 토큰이 아니면 IP로 셉니다([Rate Limit 가이드](../development/rate-limit.ko.md)).

도구 호출은 그 도구가 부르는 REST 경로의 한도에도 같은 사용자로 셉니다. 앱과 MCP 클라이언트가 그 한도를 함께 씁니다. 한도를 넘으면 `429` 도구 오류입니다.

---

## 8. 관련 문서

- [MCP 도구 개발](../development/mcp-tools.ko.md) (코드 구조, 도구 추가, 테스트)
- [인증 가이드의 MCP 토큰](auth.ko.md#mcp-토큰)
- [환경 변수](../getting-started/configuration.md)
