# 실시간 전달 (어댑터 구조)

> 구현: `app/shared/uow.py`(커밋 후 큐) · `app/db/session.py`(`get_db_committing`) ·
> `app/realtime/publisher.py`(publisher) · `app/realtime/worker_client.py`(Worker 호출) · `app/domain/timer/realtime.py`(타이머 이벤트) ·
> `app/domain/visibility/service.py`(`get_realtime_recipients`) · `app/api/v1/timers_ws.py`(inprocess 소켓) ·
> `app/api/oidc_discovery.py`(JWKS)

타이머 변경은 소유자의 다른 기기와, 공개 범위상 받을 수 있는 친구에게 실시간으로 전달됩니다.
명령·접근 판정·상태는 어느 모드에서나 backend가 결정하고, **소켓을 들고 메시지를 전달하는 부분만** 전달 모드에 따라 바뀝니다.
클라이언트는 두 모드에서 같은 계약을 쓰고 소켓 주소만 다릅니다.

---

## 1. 흐름

```mermaid
sequenceDiagram
    participant App as 앱
    participant API as backend
    participant DB
    participant Pub as publisher
    participant Sock as 소켓 서버
    App->>API: PATCH /v1/timers/{id}/pause
    API->>DB: 변경 flush, 이벤트를 커밋 후 큐에 적재
    API->>DB: commit (응답 전)
    API->>Pub: publish(users, message)
    Pub->>Sock: inprocess: 프로세스 안의 연결 / cloudflare: POST /realtime/push
    API-->>App: 200 Timer
    Sock-->>App: timer.updated (소유자의 다른 기기, 친구)
```

- 명령은 REST로만 받습니다. 소켓은 **수신 전용**입니다.
- 이벤트는 트랜잭션이 커밋된 뒤에만 나갑니다. rollback되면 나가지 않습니다.
- 커밋과 publish는 응답을 보내기 전에 끝납니다. 응답을 받은 클라이언트가 곧바로 조회해도 변경이 보입니다.

---

## 2. 두 모드

`REALTIME_BACKEND`로 고릅니다.

| | `inprocess` (기본) | `cloudflare` |
|---|---|---|
| 소켓 주소 | `wss://<api>/v1/ws/timers` | `wss://<api>/realtime/ws` |
| 소켓을 드는 곳 | backend 프로세스 (`ConnectionManager`) | realtime Worker와 사용자별 Durable Object (`UserHub`) |
| 전달 | 같은 프로세스의 연결로 보냄 | Worker에 `POST /realtime/push` |
| JWT 검증 | backend | Worker가 issuer의 `jwks_uri`에서 받은 공개 키로 검증 |
| 인증 실패 | 101로 받은 뒤 1008로 닫음 | 101로 받은 뒤 1008로 닫음 |
| 소켓 수명 | 제한 없음 | 24시간. 지나면 다음 전달 때 4000으로 닫음 |
| 추가로 필요한 것 | 없음 | realtime-worker 배포, `REALTIME_PUSH_URL`, `REALTIME_WORKER_*`, issuer에 등록한 클라이언트 |

- `inprocess`는 이벤트를 **명령을 처리한 프로세스에 붙은 소켓에만** 보냅니다. backend를 한 프로세스로 운영할 때 맞습니다.
- `cloudflare`는 소켓을 분리된 메시지 서버가 들므로 backend 인스턴스 수·수명과 무관하게 전달되고, 열린 소켓이 backend 자원을 잡지 않습니다. Worker의 코드·배포·설정은 [realtime-worker](https://github.com/onprem-hipster-timer/realtime-worker) 저장소에 있습니다.
- 모드를 바꿀 때 backend는 `REALTIME_BACKEND`(와 push 설정)만, 클라이언트는 소켓 주소만 바꿉니다.

---

## 3. 계약

### 3.1 메시지 봉투

서버 → 클라이언트 메시지는 모두 같은 봉투입니다 (`app/websocket/base.py` `WSServerMessage`).

```json
{
  "id": "6f1c0c1e-8a53-4d6e-9d0a-2b1f5f0c9a11",
  "type": "timer.updated",
  "from_user": "<행위자 sub>",
  "timestamp": "2026-11-06T10:30:00+0000",
  "payload": {
    "action": "pause",
    "actor_name": "<행위자 표시명 또는 null>",
    "timer": { "id": "…", "status": "PAUSED", "elapsed_time": 1800, "updated_at": "2026-11-06T10:30:00+0000", "…": "…" }
  }
}
```

| 필드 | 설명 |
|---|---|
| `id` | 메시지 ID (UUID). 클라이언트가 중복 제거에 씁니다 |
| `type` | 아래 표 |
| `from_user` | 변경을 일으킨 사용자의 `sub`. `connected`는 `null` |
| `timestamp` | 메시지를 만든 시각 (UTC) |
| `payload.action` | 아래 표 |
| `payload.actor_name` | 행위자의 표시명 (JWT `name` 클레임). 없으면 `null` |
| `payload.timer` | 커밋된 타이머. [`TimerData`](https://github.com/onprem-hipster-timer/backend/blob/main/app/domain/timer/schema/ws.py)로 타이머 자체 필드만 담고, REST `Timer`(`TimerRead`)의 관계 필드 `schedule`·`todo`·`tags`·`visibility_level`·`is_shared`는 없습니다 (반영 방법은 5장). 시각은 모두 UTC |
| `payload.timer_id` | `timer.deleted`에만 있음 |

| `type` | `action` | `payload.timer` |
|---|---|---|
| `timer.created` | `start` | 타이머 |
| `timer.updated` | `pause`, `resume`, `stop`, `cancel`, `update`, `expire` | 타이머 |
| `timer.deleted` | `delete` | `null` (`timer_id`로 식별) |
| `connected` | — | — (`payload`는 `{}`) |

- 연결 Todo의 status가 바뀌면 그 Todo의 RUNNING·PAUSED 타이머마다 `timer.updated`가 나갑니다. `DONE`은 `stop`, `CANCELLED`는 `cancel`, `UNSCHEDULED`·`SCHEDULED`는 `update`(타이머는 그대로이고 `updated_at`만 바뀜)입니다 ([도메인 이벤트](domain-events.ko.md) §5).
- 한 트랜잭션에서 같은 타이머의 `update`는 마지막 상태로 하나만 나갑니다.
- 시각은 REST 응답(`timezone=UTC`)과 같은 형식(`2026-11-06T10:30:00+0000`, `CustomModel`)으로 직렬화합니다. 같은 타이머 상태면 이벤트와 REST 응답의 `updated_at` 문자열이 같습니다.
- `expire`는 만료된 RUNNING 타이머를 PAUSED로 확정했을 때 나갑니다. 같은 요청의 `stop`·`cancel`·`update`가 뒤따를 수 있습니다 ([타이머 가이드](../guides/timer.ko.md)의 "만료").
- `elapsed_time`은 저장된 누적값입니다. RUNNING이면 클라이언트가 `min(allocated_duration, elapsed_time + now - started_at)`으로 표시합니다 ([타이머 가이드](../guides/timer.ko.md)의 elapsed_time 계산 규칙).
- 클라이언트 → 서버 메시지는 문자열 `ping`뿐이고 서버는 `pong`으로 답합니다. 그 외는 무시합니다.
- 연결 직후 서버가 `connected`를 보냅니다. 연결 시 타이머 목록을 보내지 않으므로 클라이언트가 REST로 맞춥니다 (5장).

### 3.2 받는 사람

받는 사람은 **소유자 본인**(다른 기기 동기화)과 `VisibilityService.get_realtime_recipients`가 돌려주는 사용자입니다.

| 타이머 공개 범위 | 받는 친구 |
|---|---|
| 설정 없음, `PRIVATE`, `ALLOWED_EMAILS` | 없음 |
| `FRIENDS`, `PUBLIC` | 소유자의 친구 전원 |
| `SELECTED_FRIENDS` | 소유자의 친구 중 허용 목록에 있는 사용자 |

- 결과는 항상 `can_access`가 허용하는 사용자의 부분집합입니다. 친구가 아닌 사용자는 `PUBLIC`이어도 실시간으로 받지 않고 REST 조회로만 봅니다.
- 삭제 이벤트의 받는 사람은 공개 범위 설정을 지우기 **전에** 계산합니다.
- 받는 사람은 이벤트를 만들 때 정해집니다. 공개 범위를 바꿔도 이미 보낸 이벤트는 그대로이고, 범위 변경 자체는 이벤트를 보내지 않습니다.

### 3.3 push (backend → Worker, `cloudflare` 모드)

```http
POST <REALTIME_PUSH_URL>
Authorization: Bearer <JWT>
Content-Type: application/json

{"users": ["<sub>", "…"], "message": { …봉투… }}
```

- `users`는 1~40명입니다. publisher가 40명씩 나눠 보냅니다.
- Worker 응답: `202` 접수, `400` 형식 오류, `401`·`403` 토큰이 맞지 않음, `404` Worker에 토큰 설정이 없음, `413` 41명 이상. `202`는 접수만 뜻하고, 각 사용자의 Durable Object가 `message`를 JSON 그대로 소켓에 보냅니다.
- 토큰을 받지 못함·연결 오류·5xx는 한 번 재시도하고 4xx는 재시도하지 않습니다. 이벤트 하나에 쓰는 시간은 재시도를 포함해 약 2초(`PUSH_DEADLINE_SECONDS`)입니다.
- 실패는 요청을 실패시키지 않고 `realtime_push_failed id=… users=… status=… error=…` 경고 로그만 남깁니다. 다시 보내지 않으므로 클라이언트 재동기화가 이를 메웁니다.

### 3.4 backend가 Worker를 부르는 토큰

backend가 Worker를 부르는 요청은 모두 issuer가 서명한 JWT를 싣습니다. push와 알림 wake([푸시 알림](notification.ko.md#62-external))가 같은 클라이언트와 같은 토큰을 씁니다.

| | 값 |
|---|---|
| 받는 방법 | issuer discovery의 `token_endpoint`에 `client_credentials` grant. `REALTIME_WORKER_CLIENT_ID`, `REALTIME_WORKER_CLIENT_SECRET`, `REALTIME_WORKER_AUDIENCE`를 본문에 넣습니다 (`client_secret_post`) |
| 다시 쓰기 | 만료 30초 전까지 프로세스 메모리에 두고 다시 씁니다. Worker가 `401`로 답하면 버리고 다음 호출이 새로 받습니다 |
| Worker의 확인 | 서명·`iss`·만료가 맞지 않으면 `401`, `aud`에 Worker의 `BACKEND_JWT_AUDIENCE`가 없거나 `sub`가 `BACKEND_JWT_SUBJECTS`에 없으면 `403` |

- 토큰의 쓰임새는 `aud`로 가릅니다. 그래서 `REALTIME_WORKER_AUDIENCE`는 backend의 다른 audience 설정과 달라야 합니다.
- 클라이언트의 비밀 값은 backend와 issuer만 가지고, Worker에는 토큰만 갑니다.
- 가진 토큰이 없을 때의 첫 호출은 토큰 요청까지 `PUSH_DEADLINE_SECONDS` 안에 마쳐야 합니다. 기한을 넘긴 토큰 요청은 계속 돌아 다음 호출이 그 토큰을 씁니다.

### 3.5 Worker의 회원 JWT 검증

Worker는 backend와 같은 액세스 토큰을 인증 서버의 공개 키로 직접 검증합니다. 공개 키 주소는 issuer의 discovery 문서(`OIDC_ISSUER_URL` 아래의 `.well-known/openid-configuration`)가 가리키는 `jwks_uri`입니다.

---

## 4. backend에서 이벤트 보내기

```python
# 서비스: 변경을 flush한 뒤 적재
from app.shared.uow import enqueue_after_commit

enqueue_after_commit(session, {"users": {"<sub>", ...}, "message": envelope_dict})
```

```python
# 라우트: 응답 전에 커밋
session: Session = CommittingSession
```

- `enqueue_after_commit`의 항목은 **루트 트랜잭션이 커밋된 뒤에만** sink로 넘어갑니다. rollback·close면 버려집니다.
- SAVEPOINT(`begin_nested`) 안에서는 적재하지 않습니다. SAVEPOINT만 rollback돼도 항목이 남아 바깥 커밋 때 나갑니다.
- `key`를 주고 적재하면 같은 `key`로 먼저 적재된 항목은 빠지고 마지막 것만 나갑니다. 타이머 `update`는 `(update, timer_id)`를 씁니다.
- 도메인 이벤트 큐(`collect_event`, 커밋 전에 같은 트랜잭션에서 처리)와는 별개입니다 ([도메인 이벤트](domain-events.ko.md)).
- 쓰기 라우트는 `CommittingSession`(`Depends(get_db_committing, scope="function")`, `app/db/session.py`)을 씁니다. `scope="function"`이 빠지면 커밋과 publish가 응답 뒤로 밀립니다. `get_db_transactional` 자체에 `scope`를 주면 세션이 둘로 나뉘므로 그러지 않습니다.
- `message`는 JSON 그대로 보낼 수 있는 dict여야 합니다 (`WSServerMessage(...).model_dump(mode="json")`). 타이머 이벤트 조립은 `app/domain/timer/realtime.py`를 참고합니다.
- sink는 lifespan에서 `REALTIME_BACKEND`에 맞는 publisher로 연결됩니다 (`app/main.py`). `kick`이 있는 항목은 publisher가 아니라 푸시 알림 발송을 깨우는 waker(`app/wakeup/waker.py`)로 갑니다. 테스트에서는 `after_commit_items` fixture(`tests/conftest.py`)가 sink를 기록용 리스트로 바꿉니다.

---

## 5. 클라이언트 규칙

- **연결·재연결 직후 REST로 다시 맞춥니다.** 소켓은 연결 전이나 끊긴 동안의 메시지를 다시 보내지 않습니다.
- `id`가 이미 처리한 메시지면 버립니다.
- `payload.timer.updated_at`이 가진 값보다 이전이면 버리고, 나중이면 반영합니다. `updated_at`은 초 단위라 같을 수 있으므로, 같으면 `pause_history`가 더 긴 쪽을 반영하고(명령마다 항목이 하나씩 늘어난다) 길이도 같으면 가진 값을 유지합니다. 단, 이 클라이언트가 보낸 명령의 REST 응답은 반영합니다(`allocated_duration`을 늘리는 `PATCH`처럼 항목이 늘지 않을 수 있다). COMPLETED·CANCELLED로 끝난 타이머는 다시 활성이 되지 않으므로, 끝난 것을 본 타이머의 끝나지 않은 값은 `updated_at`과 상관없이 버립니다. REST 응답에도 같은 규칙을 씁니다.
- `timer.deleted`를 받으면 그 `timer_id`를 지운 것으로 기록하고, 이후 같은 ID의 이전 이벤트는 버립니다.
- 이벤트의 `payload.timer`는 타이머 자체 필드만 담습니다. 관계 필드(`schedule`, `todo`, `tags`, `visibility_level`, `is_shared`)는 REST 응답에만 있습니다.
- 이벤트는 가진 타이머를 **덮어쓰지 않고 자체 필드만 갱신**합니다. 관계 필드는 가진 값을 유지합니다.
- 이벤트의 `schedule_id`·`todo_id`가 가진 값과 다르면 가진 `schedule`·`todo`는 더 이상 맞지 않으므로 버리고(`null`), `GET /v1/timers/{id}`로 다시 받습니다. 링크는 `PATCH /v1/timers/{id}`(`action: update` 이벤트)로 바뀌고, 연결된 일정·할 일이 삭제될 때는 `linked_timer_policy`에 따라 `unlink`면 링크가 `null`인 `action: update` 이벤트, `delete`면 `timer.deleted`가 옵니다.
- `action: update` 이벤트는 태그(`tag_ids`) 변경을 담지 못하므로 링크가 같아도 같은 GET으로 다시 받습니다.
- 가진 적 없는 타이머의 이벤트(다른 기기에서 만든 `timer.created` 등)는 자체 필드로 넣고 같은 GET으로 관계 필드를 채웁니다.
- 이 GET과 명령·목록 응답은 모두 REST `Timer`(`TimerRead`)이고, 관계 필드는 `include_schedule`·`include_todo`·`tag_include_mode`(기본 `none`)를 줄 때만 채워집니다 (빼면 `schedule`·`todo`는 `null`, `tags`는 `[]`). REST 응답은 가진 타이머를 통째로 바꾸므로 모든 타이머 REST 호출에 같은 값을 붙입니다.
- REST 응답(다시 받은 GET 포함)과 이벤트 모두에 `updated_at` 비교와 `timer.deleted` 규칙을 그대로 적용합니다.
- 연결 Todo의 status 변경은 그 Todo의 타이머의 `timer.updated`로 옵니다 (`stop`·`cancel`·`update`). 타이머와 함께 보여 주는 Todo 정보는 이때 다시 읽습니다.
- 모든 타이머 REST 호출에 `timezone=UTC`를 붙입니다. 이벤트의 시각은 항상 UTC입니다.
- 친구 알림은 `from_user`가 내 `sub`가 아닌 이벤트로 띄웁니다.
- 연결을 유지하려면 주기적으로 `ping`을 보냅니다.
- 닫힘 코드: `1008`(인증 실패)은 토큰을 갱신하기 전까지 재연결하지 않고, `4000`(소켓 수명 만료)은 바로 재연결하고, 그 외(`4029` 연결 한도 포함)는 지수 백오프와 지터를 두고 재연결합니다.

---

## 6. 설정

| 변수 | 기본값 | 설명 |
|---|---|---|
| `REALTIME_BACKEND` | `inprocess` | `inprocess` 또는 `cloudflare` |
| `REALTIME_PUSH_URL` | (빈 값) | `cloudflare`: Worker의 push 엔드포인트 (예: `https://api.example.com/realtime/push`). 비어 있으면 push하지 않음 |
| `REALTIME_WORKER_CLIENT_ID`, `REALTIME_WORKER_CLIENT_SECRET` | (빈 값) | Worker를 부르는 토큰을 받는 클라이언트의 id와 비밀 값 |
| `REALTIME_WORKER_AUDIENCE` | (빈 값) | 그 토큰의 `audience`. Worker의 `BACKEND_JWT_AUDIENCE`와 같은 값 |

- `ENVIRONMENT=production`에서 `REALTIME_BACKEND=cloudflare`인데 `REALTIME_PUSH_URL`, `REALTIME_WORKER_*`, `OIDC_ISSUER_URL` 중 하나라도 비어 있으면 기동이 실패합니다.
- `REALTIME_WORKER_AUDIENCE`가 `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE`, `NOTIFICATION_DISPATCH_JWT_AUDIENCE` 중 하나와 같으면 기동이 실패합니다.
- inprocess 소켓의 연결 한도는 `WS_CONNECT_MAX`/`WS_CONNECT_WINDOW`입니다 (넘으면 `4029`).

### 6.1 `cloudflare` 모드 켜기

1. issuer에 backend의 클라이언트를 등록합니다. `client_credentials` grant만 쓰고, Worker용 audience 하나만 요청할 수 있게 하고, 인증 방식은 `client_secret_post`로 둡니다.
2. [realtime-worker](https://github.com/onprem-hipster-timer/realtime-worker)를 배포합니다. Worker의 `JWKS_URL`은 issuer discovery 문서의 `jwks_uri`, `JWT_ISSUER`·`JWT_AUDIENCE`는 `OIDC_ISSUER_URL`·`OIDC_AUDIENCE`와 같은 값이어야 합니다. `BACKEND_JWT_AUDIENCE`는 1번의 audience, `BACKEND_JWT_SUBJECTS`는 1번의 클라이언트 id입니다. route는 api 호스트의 `/realtime/*`입니다.
3. backend에 `REALTIME_BACKEND=cloudflare`, `REALTIME_PUSH_URL=https://<api 호스트>/realtime/push`와 1번의 클라이언트로 `REALTIME_WORKER_*`를 넣고 다시 띄웁니다.
4. 클라이언트는 `wss://<api 호스트>/realtime/ws`로 연결합니다. 메시지 계약은 `/v1/ws/timers`와 같습니다 (3절).

Worker가 받지 못하면(배포 전, 토큰 설정 불일치) backend는 `realtime_push_failed`를 로그로 남기고 응답은 정상입니다. 되돌릴 때는 `REALTIME_BACKEND=inprocess`로 바꾸고 클라이언트가 `/v1/ws/timers`로 연결하면 됩니다.

---

## 7. 테스트

| 대상 | 위치 |
|---|---|
| 커밋 후 큐 (루트 커밋, rollback, SAVEPOINT, sink 예외) | `tests/shared/test_after_commit.py` |
| 응답 전 커밋, 같은 세션 공유 | `tests/db/test_get_db_committing.py` |
| publisher (inprocess 전달, push 형식·분할·재시도·기한) | `tests/realtime/test_publisher.py` |
| Worker 호출의 토큰 (받기, 다시 쓰기, `401`, 기한) | `tests/realtime/test_worker_client.py` |
| 받는 사람과 `can_access`의 일치 | `tests/domain/visibility/test_realtime_recipients.py` |
| 타이머 이벤트 봉투와 받는 사람, REST 응답과 같은 시각 형식 | `tests/domain/timer/test_realtime_events.py` |
| REST 명령, 라우트의 `scope="function"`, 응답 시작 전 publish | `tests/test_timers_rest_commands.py` |
| 수신 전용 소켓 (`connected`, `ping`/`pong`, 이벤트 수신) | `tests/test_websocket_timers.py` |
| OIDC discovery·JWKS | `tests/test_oidc_discovery.py` |
