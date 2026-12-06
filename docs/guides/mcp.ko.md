# MCP 서버

backend는 MCP(Model Context Protocol) 서버로도 동작합니다. MCP 클라이언트(Claude, ChatGPT, VS Code 등)는 로그인한 사용자의 일정과 할 일을 읽고 바꿀 수 있습니다.

MCP 서버는 리소스 서버입니다. 토큰은 인증 서버가 발급하고, backend는 요청마다 토큰을 직접 검증합니다.

---

## 1. 주소와 설정

| 환경 변수 | 기본값 | 설명 |
|-----------|--------|------|
| `MCP_RESOURCE` | - | MCP 서버의 공개 주소(resource). 비우면 MCP 서버를 쓰지 않는다 |
| `MCP_READ_SCOPE` | `mcp:read` | 모든 MCP 요청에 필요한 scope |
| `MCP_WRITE_SCOPE` | `mcp:write` | 데이터를 바꾸는 도구에 더 필요한 scope |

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

토큰 없이 온 요청에 backend는 `401`과 메타데이터 주소를 답합니다. 메타데이터 주소는 `MCP_RESOURCE`의 호스트와 경로 사이에 `/.well-known/oauth-protected-resource`를 넣은 주소입니다(RFC 9728 3.1).

```http
HTTP/1.1 401 Unauthorized
WWW-Authenticate: Bearer scope="mcp:read mcp:write", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
```

검증하지 못한 토큰에는 같은 헤더에 `error="invalid_token"`을 더해 답합니다.

메타데이터 문서는 다음과 같습니다. `authorization_servers`는 `OIDC_ISSUER_URL`입니다.

```json
{
  "resource": "https://mcp.example.com",
  "authorization_servers": ["https://auth.example.com/"],
  "scopes_supported": ["mcp:read", "mcp:write"],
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

도구는 표의 REST 경로를 backend 안에서 부르고, 그 응답으로 답합니다. 인증, 계정 확인, 입력 검증, 오류, 요청 한도는 그 REST 경로와 같습니다. REST의 쿼리 매개변수는 도구의 인자이고, 요청 본문은 `schedule`, `todo`, `changes` 인자입니다. 모르는 필드는 REST처럼 무시합니다.

시각은 ISO 8601입니다. 결과의 시각은 UTC이고, `timezone` 인자를 주면 그 시간대로 답합니다.

목록 도구는 `limit`(기본 50, 최대 200)과 `offset`으로 나눠 답합니다. 결과의 `next_offset`이 `null`이 아니면 그 값으로 다음 부분을 받습니다.

```json
{"items": [], "total": 0, "next_offset": null}
```

`GET` 경로를 부르는 도구가 읽기 도구입니다. 도구 목록의 `readOnlyHint`는 읽기 도구에서 `true`입니다. 바꾸기·지우기 도구는 `destructiveHint`가 `true`입니다.

PostgreSQL에서 읽기 도구는 READ ONLY 트랜잭션으로 읽습니다.

---

## 4. 권한

읽기 scope만 있는 토큰은 목록과 조회 도구만 씁니다. 쓰기 도구를 부르면 backend는 도구를 실행하기 전에 `403`으로 답하고 필요한 scope를 모두 알립니다(RFC 6750 3.1).

```http
HTTP/1.1 403 Forbidden
WWW-Authenticate: Bearer error="insufficient_scope", scope="mcp:read mcp:write", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
```

다른 사람의 일정과 할 일은 없는 것과 같은 오류입니다. 공유받은 일정과 할 일은 목록과 조회 도구로 볼 수만 있습니다([접근권한](visibility.ko.md)).

계정 확인은 도구가 부르는 REST 경로의 확인 그대로이고, 거절하면 도구 오류로 답합니다.

| 계정 | 도구 오류 |
|------|-----------|
| 파기한 계정 | `401` `account_deleted` |
| 탈퇴를 신청한 계정 | `423` `account_deletion_pending` |
| 현재 약관에 동의하지 않은 계정 (`CONSENT_ENFORCED`) | `428` `consent_required` |

MCP 요청은 표시 프로필을 만들거나 고치지 않습니다. 앱을 쓴 적 없는 회원은 약관에 동의하지 않은 회원이므로, `CONSENT_ENFORCED`이면 앱에서 동의한 뒤에 씁니다.

앱의 토큰(`aud`에 `MCP_RESOURCE`가 없는 토큰)은 `401`, 게스트 토큰은 `403`입니다.

---

## 5. 오류

도구의 오류는 `isError: true`인 결과입니다. 내용은 도구가 부른 REST 경로의 상태 코드와 내용(`detail`, 도메인 오류는 `message`)입니다.

```json
{"status_code": 404, "detail": "Todo not found"}
```

입력 검증 오류는 `status_code`가 `422`이고 `detail`은 검증 오류 목록입니다.

모르는 도구는 JSON-RPC 오류 `-32602`(HTTP `400`), 모르는 메서드는 `-32601`(HTTP `404`)입니다.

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

## 8. 테스트

| 파일 | 내용 |
|------|------|
| `tests/mcp/test_server.py` | 두 판의 요청, 프로토콜 오류, Origin, 메타데이터, 기능 꺼짐 |
| `tests/mcp/test_tools.py` | 도구의 결과와 입력 검증이 REST와 같은지 |
| `tests/mcp/test_rest_call.py` | 도구가 부르는 REST 요청의 사용자, REST 오류의 도구 오류 |
| `tests/mcp/test_permissions.py` | scope, 토큰 종류, 계정 상태, 리소스 주인, 세션 종류 |
| `tests/mcp/test_boundary.py` | 본문의 적는 방식과 상관없이 같은 판정 |
| `tests/mcp/test_rate_limit.py` | 요청 한도 |
