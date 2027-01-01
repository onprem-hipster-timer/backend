# 푸시 알림

> 구현: `app/domain/notification/`(알림 서비스·핸들러·리졸버·발송) · `app/wakeup/waker.py`(깨우기) · `app/webpush/`(전송) ·
> `app/domain/push/`(구독) · `app/models/{notification,push_subscription}.py`
>
> 관련 문서: [도메인 이벤트](domain-events.ko.md) · [실시간 전달](realtime-adapter.ko.md) · [타이머 가이드](../guides/timer.ko.md)

설치한 웹 앱과 브라우저에 표준 Web Push로 알림을 보냅니다. 앱이 닫혀 있어도 도착해야 하는 알림이 대상입니다.
열린 앱의 화면을 맞추는 일은 [실시간 전달](realtime-adapter.ko.md)(WebSocket)이 하고, 푸시 알림은 그 옆의 별도 경로입니다.

---

## 1. 요구사항과 원칙

### 1.1 알림 종류

| `kind` | 성격 | 받는 사람 | 일으키는 일 |
|---|---|---|---|
| `friend.request` | 즉시 | 요청받은 사람 | 친구 요청 생성 |
| `friend.accepted` | 즉시 | 요청을 보낸 사람 | 친구 요청 수락 |
| `timer.finished` | 예약 | 타이머 소유자 | 시작·재개·연장이 종료 시각을 정하고, 일시정지·완료·취소·삭제가 없앱니다 |

받는 사람은 회원뿐입니다. 게스트는 구독을 만들 수 없고, 구독이 없는 사람에게는 알림을 만들지 않습니다.

동작은 **즉시 보내기, 예약, 예약 변경, 예약 취소** 네 가지입니다. 변경과 취소는 아직 나가지 않은 알림에만 해당합니다. 보낸 푸시는 거둘 수 없습니다.

### 1.2 원칙

- **기본 구성은 backend와 DB만으로 동작합니다.** 메시지 브로커나 외부 예약 서비스가 필요하지 않습니다. 요청이 없을 때 꺼지는 호스팅에서는 밖의 예약 서비스가 깨우게 바꿀 수 있습니다 ([6장](#6-깨우기)).
- **전달은 best-effort입니다.** 순서나 정확히 한 번을 보장하지 않습니다. 드물게 같은 알림이 두 번 나가도 `tag`가 같아 화면에는 하나만 남습니다.
- **요청은 푸시 서버를 기다리지 않습니다.** 요청은 장부에 행을 쓰기만 하고, 발송은 커밋 뒤 요청 밖에서 합니다.
- **보내기 직전에 원본을 다시 확인합니다.** 예약한 뒤에 바뀐 상태로 틀린 알림을 보내지 않으려는 것입니다.
- **저장과 깨우기는 서로를 모릅니다.** 장부는 누가 깨우는지 모르고, Waker는 장부의 내용을 모릅니다.
- **타이머의 전환 자체는 알리지 않습니다.** 일시정지나 재개는 예약된 종료 알림을 바꾸거나 지울 뿐입니다.

---

## 2. 전체 그림

```mermaid
flowchart TD
    SVC["도메인 서비스<br/>collect_event(사실)"] --> BUS["메시지 버스"]
    BUS --> H["알림 핸들러<br/>무엇을 · 언제"]
    H --> NS["알림 서비스<br/>send_now · schedule · cancel"]
    NS -->|"① 행 쓰기<br/>(요청과 같은 트랜잭션)"| LEDGER[("알림 장부<br/>notification")]
    NS -. "② kick(시각) 적재" .-> ACQ["커밋 후 큐"]
    SVC -. "타이머 실시간 이벤트" .-> ACQ
    ACQ -->|"③ 커밋되면 kick(시각)"| WAKER["Waker"]
    ACQ --> PUB["publisher"]
    WAKER -->|"④ 시각이 되면"| RUN["run_due()"]
    LEDGER -->|"보낼 시각이 된 행"| RUN
    RUN -->|"⑤ 다시 확인"| RES["리졸버<br/>지금 보내도 되나 · 문구"]
    RUN -->|"⑥ 보내기"| SENDER["PushSender"]
    SENDER --> PUSH["푸시 서버"]
    PUSH --> CLOSED["닫힌 앱<br/>알림 표시"]
    PUB --> OPEN["열린 앱<br/>화면 맞춤"]
```

- ①과 ②는 사용자의 요청과 **같은 트랜잭션**에서, 커밋 전에 일어납니다. 장부 행은 도메인 변경과 함께 커밋되고 함께 rollback됩니다.
- ③은 커밋 직후입니다. rollback되면 `kick`도 버려집니다.
- ④부터는 요청 밖입니다. 푸시 서버를 부르는 곳은 여기뿐입니다(시험 전송 `POST /v1/push/test` 제외).

---

## 3. 구성 요소와 인터페이스

| 구성 요소 | 위치 | 책임 |
|---|---|---|
| 알림 핸들러 | `app/domain/notification/event_handlers.py` | 도메인 이벤트를 받아 알림 서비스를 부릅니다 |
| 타이머 종료 알림의 예약 | `app/domain/notification/timer_finished.py` | 타이머의 현재 행을 읽어 종료 알림을 예약하거나 취소합니다 |
| 알림 서비스 | `app/domain/notification/service.py` | `send_now`·`schedule`·`cancel`. 요청의 세션으로 장부 행만 바꿉니다 |
| 알림 장부 | `app/models/notification.py`, `app/crud/notification.py` | 행 저장, 보낼 행 조회, 잡기(claim), 결과 기록 |
| Waker | `app/wakeup/waker.py` | `run_due()`를 언제 돌릴지 정합니다 |
| `run_due()` | `app/domain/notification/dispatcher.py` | 보낼 시각이 된 행을 잡아 리졸버와 `PushSender`로 넘기고 결과를 기록합니다 |
| 리졸버 | `app/domain/notification/resolvers.py` | 종류별로 지금 보낼지와 문구를 정합니다 |
| `PushSender` | `app/webpush/sender.py` | 구독 하나에 메시지 하나를 Web Push로 보냅니다 |
| 구독 서비스 | `app/domain/push/service.py` | 구독 등록·삭제, 전송 결과에 따른 구독 정리 |

!!! note "`app/webpush/`라는 이름"
    `REALTIME_PUSH_URL`의 "push"는 backend가 realtime Worker로 소켓 메시지를 넘기는 것을 뜻합니다.
    기기로 보내는 알림과 섞이지 않게 Web Push 쪽은 `webpush`로 부릅니다.

### 3.1 알림 서비스

핸들러가 쓰는 창구입니다. 요청의 세션을 그대로 쓰고 commit하지 않습니다.

```python
# app/domain/notification/service.py
def schedule(session, *, owner_id: str, kind: NotificationKind, dedupe_key: str, due_at: datetime,
             expires_at: datetime, resource_id: UUID | None = None, payload: dict | None = None) -> None: ...

def send_now(session, *, owner_id: str, kind: NotificationKind, dedupe_key: str, expires_at: datetime,
             resource_id: UUID | None = None, payload: dict | None = None) -> None: ...

def cancel(session, *, owner_id: str, dedupe_key: str) -> None: ...
```

- `owner_id`는 행위자가 아니라 **받는 사람**입니다.
- `schedule`은 upsert입니다. 같은 `(owner_id, dedupe_key)` 행이 없으면 만들고, 있으면 내용을 바꾸고 `pending`으로 돌립니다. **예약 변경은 같은 키로 다시 부르는 것입니다.**
- 같은 `due_at`으로 이미 보냈거나(`sent`) 보내는 중인(`sending`) 행이면 아무것도 하지 않습니다. 같은 알림을 두 번 보내지 않으려는 것입니다.
- `send_now`는 `due_at`이 지금인 `schedule`입니다.
- `cancel`은 아직 나가지 않은 행(`pending`·`sending`)을 지웁니다. 없으면 아무 일도 없습니다.
- 푸시가 꺼져 있거나 받는 사람에게 구독이 없으면 행을 만들지 않습니다.
- `schedule`과 `send_now`는 커밋 후 큐에 `{"kick": "notification", "due_at": …}`를 적재합니다. `due_at`은 이 트랜잭션에서 예약한 시각 중 가장 이른 값이고, 트랜잭션당 한 번만 나갑니다. `cancel`은 깨울 시각을 당기지 않으므로 적재하지 않습니다.
- upsert는 `INSERT … ON CONFLICT DO UPDATE`입니다. 같은 키를 쓰는 요청이 겹쳐도 실패하지 않습니다.

### 3.2 Waker

```python
# app/wakeup/waker.py
class Waker(Protocol):
    def kick(self, due_at: datetime) -> None: ...
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
```

- `kick(due_at)`은 "늦어도 이 시각에는 장부를 보라"는 신호입니다. 커밋 직후 동기적으로 불리고 예외를 던지지 않습니다.
- `app/main.py`의 `route_after_commit`이 커밋 후 큐의 `kick` 항목은 Waker로, 나머지는 publisher로 넘깁니다.
- 동작은 [6장](#6-깨우기)에 있습니다.

### 3.3 run_due와 리졸버

```python
# app/domain/notification/dispatcher.py
def run_due(now: datetime, *, limit: int = 100,
            sender_factory: Callable[[], PushSender] = create_push_sender) -> RunResult: ...
# RunResult(sent: int, skipped: int, failed: int, next_due_at: datetime | None)

# app/domain/notification/resolvers.py
Decision = Send | Skip | Reschedule
# Send(title, body, url, ttl, urgency="normal") · Skip(reason) · Reschedule(due_at, expires_at)

@resolver(NotificationKind.TIMER_FINISHED)
def resolve_timer_finished(session: Session, notification: Notification, now: datetime) -> Decision: ...
```

- 리졸버는 종류마다 하나입니다. 종류를 추가할 때 `run_due()`를 고치지 않습니다.
- `now`를 인자로 받아 테스트에서 시각을 정합니다.

### 3.4 PushSender

```python
# app/webpush/sender.py
class PushSender(Protocol):
    def send(self, subscription: SubscriptionInfo, message: PushMessage) -> SendResult: ...  # 예외를 던지지 않는다
    def close(self) -> None: ...

# PushMessage(title, body, url, tag, ttl, urgency, topic)
# SendResult(outcome: "ok" | "gone" | "retry" | "rejected", status: int | None, retry_after: float | None)
```

---

## 4. 데이터 모델

시각은 모두 naive UTC입니다 ([Timezone](timezone.ko.md)). 두 테이블 모두 `id`·`created_at`·`updated_at`이 있습니다.

### 4.1 `push_subscription`

기기(브라우저 프로필)마다 한 행입니다.

| 컬럼 | 설명 |
|---|---|
| `owner_id` (index) | 소유자 `sub` |
| `endpoint` (unique) | 푸시 서버가 준 주소 |
| `p256dh`, `auth` | 본문을 이 기기만 읽을 수 있게 암호화하는 데 쓰는 값 |
| `vapid_key_id` | 등록할 때의 VAPID 공개 키 식별값 |
| `locale`, `timezone` | 문구 언어, IANA 시간대 |
| `user_agent` | 기기 구분 표시용 |
| `last_seen_at` | 앱이 마지막으로 등록한 시각 |
| `last_success_at` | 푸시 서버가 마지막으로 접수한 시각 |
| `failure_count`, `first_failure_at` | 마지막 성공 뒤 이어진 거절의 횟수와 첫 시각 |

### 4.2 `notification`

알림 장부입니다. 알림 하나가 한 행입니다.

| 컬럼 | 설명 |
|---|---|
| `owner_id` | 받는 사람 `sub` |
| `kind` | 알림 종류 |
| `dedupe_key` | 알림 하나의 고정 키. `UNIQUE(owner_id, dedupe_key)` |
| `resource_id` | 리졸버가 다시 읽을 원본의 id |
| `due_at` | 보낼 시각. `INDEX(status, due_at)` |
| `retry_at` | 일시 오류 뒤 다시 보낼 시각. 없으면 `null` |
| `expires_at` | 이 시각부터는 보내지 않습니다 |
| `status` | 아래 상태 |
| `payload` (JSON) | 원본에서 다시 읽을 수 없는 값 |
| `attempts` | 예약한 뒤 보내려고 잡은 횟수 |
| `claimed_at`, `sent_at` | 마지막으로 잡은 시각, 마지막으로 보낸 시각 |
| `last_error` | 보내지 않았거나 보내지 못한 이유 |

```mermaid
stateDiagram-v2
    direction LR
    [*] --> pending: schedule · send_now
    pending --> sending: run_due가 잡음
    sending --> sent: 기기 하나 이상에 접수됨
    sending --> skipped: 보내지 않기로 함
    sending --> failed: 다시 시도하지 않음
    sending --> pending: 일시 오류 · 미룸 · 실행이 끊김
    pending --> skipped: expires_at이 지남
```

- 행은 `due_at`이 되면, `retry_at`이 있으면 `retry_at`이 되면 보낼 수 있습니다. 재시도는 `retry_at`만 바꿉니다. `due_at`이 그대로여야 재시도로 보낸 알림을 원래 시각으로 다시 예약해도 이미 보낸 것으로 알아봅니다.
- 끝난 행(`sent`·`skipped`·`failed`)이나 `sending` 행에 다른 `due_at`으로 `schedule`이 오면 `pending`으로 돌아가 처음부터 다시 시작합니다.
- 잡기(`claim`)는 조건부 UPDATE라 여러 실행이 겹쳐도 한 곳만 잡습니다. 결과 기록(`finish`)도 자기가 잡은 행일 때만 하므로, 보내는 사이에 바뀐 예약을 덮어쓰지 않습니다.

---

## 5. 흐름

### 5.1 종류별 값

| `kind` | `dedupe_key` | `due_at` | `expires_at` | TTL | Urgency |
|---|---|---|---|---|---|
| `friend.request` | `friend:{friendship_id}:request` | 지금 | 24시간 뒤 | 최대 86400초 | `normal` |
| `friend.accepted` | `friend:{friendship_id}:accepted` | 지금 | 24시간 뒤 | 최대 86400초 | `normal` |
| `timer.finished` | `timer:{timer_id}:finished` | 종료 기준 시각 | `due_at` + 10분 | 최대 600초 | `high` |

TTL은 `expires_at`까지 남은 시간을 넘지 않습니다.

### 5.2 즉시 알림과 친구 요청

```mermaid
sequenceDiagram
    participant App as 요청자의 앱
    participant API as backend (요청)
    participant DB
    participant W as Waker
    participant R as run_due
    participant Push as 푸시 서버
    participant Dev as 받는 사람의 기기
    App->>API: POST /v1/friends/requests
    API->>DB: friendship INSERT, FriendRequestSent 수집
    API->>DB: 핸들러가 send_now, 장부 INSERT (due_at = 지금)
    API->>DB: commit
    API->>W: kick(지금)
    W->>R: run_due(now)
    R->>DB: 행 잡기, commit
    R->>DB: 리졸버가 friendship을 다시 읽음
    R->>Push: 구독마다 POST endpoint
    Push-->>R: 201
    R->>DB: sent 기록
    Push-->>Dev: 알림 표시
```

- 받는 사람은 이벤트가 아니라 `friendship` 행에서 읽습니다.
- 리졸버는 요청이면 아직 `PENDING`인지, 수락이면 아직 `ACCEPTED`인지와 상대가 휴면 계정이 아닌지 확인합니다.
- 즉시 알림(`INSTANT_KINDS`)은 받는 사람마다 한 시간에 `NOTIFICATION_INSTANT_HOURLY_LIMIT`개까지 보냅니다. 넘은 알림은 `skipped`로 닫습니다.

### 5.3 예약 알림과 타이머 종료

알림 시각은 **종료 기준 시각**입니다. `app/domain/timer/expiry.py`의 `end_reference_time`이 만료 계산과 같은 식으로 구하고, 예약과 리졸버가 함께 씁니다.

| 타이머 상태 | 종료 기준 시각 |
|---|---|
| `RUNNING` | `started_at + (allocated_duration − elapsed_time)` |
| 만료로 멈춤 (`PAUSED`이고 `elapsed_time ≥ allocated_duration`) | `paused_at` (확정된 만료 시각) |
| 그 밖 (사용자가 멈춤, `COMPLETED`, `CANCELLED`, 타이머 없음) | 없음 |

핸들러는 어떤 명령이었는지 묻지 않습니다. `sync_timer_finished`가 현재 행의 종료 기준 시각을 구해 있으면 `schedule`, 없으면 `cancel`을 부릅니다.

| `TimerService`의 전환 | 이벤트 | 장부 |
|---|---|---|
| `create_timer` | `TimerExpiryChanged` | 예약 |
| `pause_timer` | `TimerExpiryChanged` | 취소 |
| `pause_timer` (이미 만료된 타이머) | 없음. 만료만 확정합니다 | 그대로. 아직 안 나갔으면 나갑니다 |
| `resume_timer` | `TimerExpiryChanged` | 예약 |
| `update_timer` (연장 포함) | `TimerExpiryChanged` | 다시 계산해 예약 또는 취소 |
| `stop_timer`·`mark_completed` | `TimerCompleted` | 취소 |
| `cancel_timer`·`mark_cancelled` | `TimerCancelled` | 취소 |
| `delete_timer` | `TimerExpiryChanged` | 취소 |
| 연결 Todo·Schedule과 함께 삭제 | 없음 | 행이 남고 리졸버가 건너뜁니다 |

```mermaid
sequenceDiagram
    participant App as 앱
    participant API as backend (요청)
    participant DB
    participant W as Waker
    participant R as run_due
    participant Push as 푸시 서버
    App->>API: POST /v1/timers (25분)
    API->>DB: 타이머 INSERT, 장부 upsert (due_at = 종료 시각), commit
    API->>W: kick(종료 시각)
    App->>API: PATCH /v1/timers/{id} (10분 연장)
    API->>DB: 타이머 UPDATE, 같은 키로 upsert (due_at 변경), commit
    API->>W: kick(바뀐 종료 시각)
    W->>R: 바뀐 due_at 도달
    R->>DB: 행 잡기, commit
    R->>DB: 리졸버가 타이머를 다시 읽어 종료를 확인
    R->>Push: 구독마다 POST endpoint
    R->>DB: sent 기록, 다음 시각 조회
    R-->>W: next_due_at
```

- 리졸버는 종료 기준 시각이 없으면 건너뛰고(`Skip`), 지금보다 뒤면 그 시각으로 미루고(`Reschedule`), 됐으면 보냅니다(`Send`).
- **발송은 타이머 행을 바꾸지 않습니다.** 만료는 다음 명령이 올 때 확정합니다 ([타이머 가이드](../guides/timer.ko.md#만료)).
- 구독이 없는 동안 시작한 타이머에는 행이 없습니다. 그래서 `PushService.register`가 구독을 새로 만들거나 다른 사용자의 구독을 넘겨받으면 `schedule_running_timers`가 소유자의 실행 중인 타이머 가운데 아직 끝나지 않은 것을 같은 `sync_timer_finished`로 예약합니다.

### 5.4 `run_due()`의 처리 순서

1. 2분 넘게 `sending`인 행을 `pending`으로 되돌립니다. 보내던 실행이 끊긴 것으로 봅니다.
2. `expires_at`이 지난 `pending` 행을 `skipped`로 닫습니다. 멈췄다 다시 켠 뒤에 밀린 알림을 한꺼번에 보내지 않습니다.
3. 보낼 시각이 된 `pending` 행을 이른 것부터 `limit`개 읽습니다.
4. 행마다 잡고 커밋합니다. 푸시 서버를 기다리는 동안 DB 트랜잭션을 열어 두지 않습니다.
5. 공통 확인(유효 시간, 받는 사람의 휴면 여부, 구독, 즉시 알림의 시간당 상한)과 종류별 리졸버로 보낼지 정합니다.
6. 보내기로 했으면 받는 사람의 모든 구독으로 보내고, 결과에 따라 구독을 정리합니다 ([7.3절](#73-응답-처리)).
7. 결과를 기록합니다. 하나라도 접수되면 `sent`입니다. 접수된 것이 없고 일시 오류가 있으면 1분 뒤나 푸시 서버의 `Retry-After` 중 늦은 쪽에, `expires_at` 안에서 모두 3번까지 시도합니다. 그 밖에는 `failed`입니다.
8. 남은 `pending` 행을 보낼 수 있게 되는 가장 이른 시각을 돌려줍니다.

행 하나를 처리하다 예외가 나면 로그를 남기고 다음 행으로 넘어갑니다. 그 행은 `sending`으로 남아 1번이 되돌립니다.

---

## 6. 깨우기

`NOTIFICATION_WAKER`로 고릅니다. 두 모드는 같은 장부와 같은 `run_due()`를 쓰고, 누가 언제 부르는지만 다릅니다.

| | `inprocess` (기본) | `external` |
|---|---|---|
| 맞는 곳 | 늘 켜져 있는 프로세스 | 요청이 없으면 꺼지는 호스팅(scale-to-zero) |
| 깨우는 주체 | backend 프로세스의 asyncio 태스크 | 밖의 예약 서비스 |
| `kick(due_at)` | 자고 있는 루프를 깨웁니다 | 예약 서비스에 `due_at`을 알립니다 |
| 시각이 되면 | 루프가 `run_due()`를 부릅니다 | 예약 서비스가 `POST /internal/notifications/dispatch`를 부릅니다 |
| 다시 켜진 뒤 | 기동할 때 `run_due()`를 한 번 돌립니다 | 상태가 DB에 있어 다음 dispatch가 이어받습니다 |
| 추가로 필요한 것 | 없음 | 예약 서비스, issuer에 등록한 클라이언트, `REALTIME_WORKER_*`, `NOTIFICATION_DISPATCH_JWT_*`, `NOTIFICATION_WAKE_URL`(선택) |

두 모드 모두 예약을 미루거나 취소하면 예전 시각에 한 번 깰 수 있습니다. 보낼 행이 없으면 아무 일도 하지 않습니다. 실행이 겹쳐도 잡기가 조건부 UPDATE라 한 곳만 보냅니다.

### 6.1 `inprocess`

`InProcessWaker`는 푸시를 켰을 때만 lifespan이 시작하고 멈춥니다.

- 기동하면 `run_due()`를 한 번 돌립니다. 꺼져 있던 동안 밀린 알림 중 유효한 것이 이때 나갑니다.
- 그 뒤로는 `next_due_at`이나 `kick`이 알린 시각 중 이른 쪽까지 잡니다. 단, 60초를 넘겨 자지 않습니다. `kick`은 같은 프로세스만 깨우므로, 다른 프로세스가 만든 예약은 이 상한 안에 발견합니다.
- `run_due()`는 스레드풀에서 돌아 이벤트 루프를 막지 않습니다.

### 6.2 `external`

`ExternalWaker`는 backend 프로세스에서 아무것도 돌리지 않습니다. backend가 아는 것은 아래 계약뿐이고, 예약 서비스가 무엇인지는 모릅니다.
[realtime-worker](https://github.com/onprem-hipster-timer/realtime-worker) 저장소가 이 계약의 예약 서비스 구현을 제공합니다.

```mermaid
sequenceDiagram
    participant API as backend
    participant Ext as 예약 서비스
    Note over API: 요청이 커밋됨
    API->>Ext: POST NOTIFICATION_WAKE_URL, 본문은 due_at
    Note over Ext: 그 시각까지 대기
    Ext->>API: POST /internal/notifications/dispatch
    Note over API: run_due()
    API-->>Ext: 200 sent · skipped · failed · next_due_at
    Note over Ext: next_due_at이 있으면 그 시각에 다시 부름
```

| | 계약 |
|---|---|
| wake 요청 (backend → 예약 서비스) | `POST <NOTIFICATION_WAKE_URL>`, `Authorization: Bearer <JWT>`, 본문 `{"due_at": "<UTC ISO 8601>"}`. 늦어도 이 시각에는 dispatch를 불러 달라는 뜻입니다. 예약 서비스는 이미 잡아 둔 시각보다 이를 때만 당깁니다. 즉시 알림의 `due_at`은 지금입니다 |
| wake 응답 | 2xx면 접수입니다. 본문은 읽지 않습니다 |
| wake 실패 | 요청을 실패시키지 않고 `notification_wake_failed` 경고 로그만 남깁니다. 토큰을 받지 못함·연결 오류·5xx는 한 번 재시도하고 그 밖의 응답은 재시도하지 않습니다. 토큰 요청과 재시도를 포함해 약 2초(`WAKE_DEADLINE_SECONDS`)까지만 씁니다 |
| dispatch 요청 (예약 서비스 → backend) | `POST /internal/notifications/dispatch`, `Authorization: Bearer <JWT>`. 본문은 없습니다 |
| dispatch 응답 | `200 {"sent": 1, "skipped": 0, "failed": 0, "next_due_at": "<UTC ISO 8601 또는 null>"}`. 네 키가 항상 있습니다. 푸시가 꺼져 있으면 `0`과 `null`입니다 |
| 주기 호출 | 예약 서비스는 잡아 둔 시각과 별개로 dispatch를 주기적으로(예: 5분마다) 부릅니다. 전달되지 않은 wake를 메웁니다 |

- wake에는 시각만 담습니다. 내용은 장부에 있으므로 취소는 알리지 않습니다.
- 알리는 시각은 그 트랜잭션에서 예약한 시각 중 가장 이른 값입니다. 더 이른 예약이 이미 있으면 그때 알렸습니다.
- dispatch는 되풀이하거나 겹쳐 불러도 됩니다. 이미 잡았거나 보낸 행은 다시 보내지 않습니다.
- 한 번에 `limit`개를 넘게 밀려 있으면 `next_due_at`이 이미 지난 시각입니다. 예약 서비스는 곧바로 다시 부릅니다.
- `NOTIFICATION_WAKE_URL`이 비어 있으면 wake를 보내지 않습니다. 그때 알림은 주기 호출의 간격만큼 늦을 수 있습니다.
- 요청을 처리하는 동안에만 CPU를 주는 호스팅에서는 커밋과 `kick`이 응답 전에 끝나야 합니다. 그래서 알림을 만드는 쓰기 라우트는 `CommittingSession`을 씁니다.
- dispatch 엔드포인트는 모드와 상관없이 토큰 설정이 있으면 동작합니다.

### 6.3 wake와 dispatch의 토큰

두 요청 모두 issuer가 서명한 JWT로 확인합니다. 부르는 쪽은 issuer에 등록한 자기 클라이언트로 `client_credentials` 토큰을 받고, 받는 쪽은 issuer의 공개 키로 확인합니다.

| 요청 | 부르는 쪽이 가진 것 | 받는 쪽이 확인하는 것 |
|---|---|---|
| wake | `REALTIME_WORKER_CLIENT_ID`, `REALTIME_WORKER_CLIENT_SECRET`. 토큰의 `audience`는 `REALTIME_WORKER_AUDIENCE` | 서명, `iss`, 만료, `aud`, `sub` |
| dispatch | 예약 서비스의 클라이언트 id와 비밀 값 | 서명, `iss`, 만료, `aud`에 `NOTIFICATION_DISPATCH_JWT_AUDIENCE`가 있는지, `sub`가 `NOTIFICATION_DISPATCH_JWT_SUBJECTS`에 있는지 |

| dispatch의 거절 | 경우 |
|---|---|
| `401` | 토큰이 없거나 서명·발급자·만료가 맞지 않거나 `OIDC_JWT_ALGORITHMS`에 없는 알고리즘입니다 |
| `403` | `aud`나 `sub`가 맞지 않습니다 |
| `404` | `NOTIFICATION_DISPATCH_JWT_AUDIENCE`나 `NOTIFICATION_DISPATCH_JWT_SUBJECTS`가 비어 있습니다 |

- 각 클라이언트는 `client_credentials`만 쓰고 자기 audience 하나만 요청할 수 있게 등록합니다.
- 토큰의 쓰임새는 `aud`로 가릅니다. 그래서 두 audience는 서로 다르고 `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE`와도 달라야 합니다. 같으면 기동하지 않습니다.
- wake의 토큰은 소켓 push와 함께 씁니다. 받는 방법과 다시 쓰는 규칙은 [실시간 전달](realtime-adapter.ko.md#34-backend가-worker를-부르는-토큰)에 있습니다.
- dispatch의 확인은 Kratos 훅과 같은 코드(`app/core/auth/service_token.py`)가 합니다.
- issuer가 답하지 않는 동안에는 토큰을 새로 받을 수 없어 wake와 dispatch가 멈출 수 있습니다. 행은 장부에 남고, 그 뒤의 dispatch가 `expires_at`이 지나지 않은 것을 보냅니다.
- `ORIGIN_VERIFY_HEADER`를 설정했으면 dispatch 요청에도 그 헤더가 있어야 합니다. 예약 서비스는 그 헤더를 붙이는 앞단을 거쳐 부릅니다.

---

## 7. Web Push 전송 규칙

### 7.1 헤더

- **TTL**은 푸시 서버가 오프라인인 기기를 기다리는 시간입니다. Web Push의 필수 헤더입니다.
- **Urgency**는 기본이 `normal`이고, 제시간이 중요한 타이머 종료만 `high`입니다.
- **Topic**은 푸시 서버에 아직 남아 있는 같은 Topic의 메시지를 새 메시지로 바꿉니다. 암호화되지 않는 헤더라 `dedupe_key` 원문 대신 해시(`topic_for`)를 씁니다.

### 7.2 본문

선언형 웹 푸시(Declarative Web Push) JSON 하나로 보냅니다. 이 형식을 아는 브라우저는 바로 표시하고, 다른 브라우저에서는 서비스 워커가 같은 JSON을 읽어 표시합니다.

```json
{
  "web_push": 8030,
  "notification": {
    "title": "집중 시간이 끝났어요",
    "body": "알고리즘 공부 · 25분",
    "navigate": "https://app.example.com",
    "tag": "<dedupe_key의 해시>"
  }
}
```

- 제목은 100자, 본문은 400자까지 싣고 넘으면 자릅니다. 푸시 서버가 크기 때문에 거절하지 않는 4096바이트 안에 들게 하려는 것입니다.
- `navigate`는 `APP_BASE_URL`입니다.
- `tag`는 `Topic`과 같은 값입니다. 기기 화면에 이미 뜬 같은 `tag`의 알림을 바꿉니다.
- 본문은 구독의 키로 암호화되어(`aes128gcm`) 푸시 서버가 읽지 못합니다.

### 7.3 응답 처리

| 응답 | `outcome` | 구독 |
|---|---|---|
| 2xx | `ok` | 성공 시각을 남기고 이어진 거절 횟수를 지웁니다 |
| 404, 410 | `gone` | 지웁니다 |
| 429, 5xx, 네트워크 오류 | `retry` | 그대로 둡니다 |
| 그 밖 | `rejected` | 거절 횟수를 셉니다. 3번 이상, 하루 넘게 이어지면 지웁니다 |

거절을 받자마자 지우지 않는 것은 VAPID 설정이 잘못됐을 때 구독이 한꺼번에 없어지지 않게 하려는 것입니다.

### 7.4 VAPID와 라이브러리

- 서버가 VAPID 키 한 쌍으로 요청에 서명합니다. 키를 바꾸면 기존 구독은 쓸 수 없고, 앱이 새 키로 다시 구독해야 합니다.
- 본문 암호화는 `http-ece`, 서명은 `py-vapid`, 요청은 `httpx`가 맡고, 헤더와 응답 해석은 `app/webpush/sender.py`가 합니다.

---

## 8. 구독 수명주기의 서버 규칙

- 앱은 열 때마다 구독을 다시 등록합니다. 같은 `endpoint`면 내용과 `last_seen_at`을 바꿉니다.
- **같은 `endpoint`가 다른 사용자로 오면 소유자를 바꿉니다.** 한 기기의 알림은 마지막으로 등록한 사용자에게만 갑니다.
- 로그아웃할 때 앱이 구독을 지웁니다.
- 사용자의 구독이 `PUSH_SUBSCRIPTION_LIMIT`를 넘으면 가장 오래 등록되지 않은 것부터 지웁니다.
- `endpoint`는 기본 포트의 https 주소이고 호스트가 `PUSH_ENDPOINT_ALLOWED_HOSTS`에 있어야 합니다. 등록할 때와 보낼 때 모두 확인합니다.
- 계정을 파기하면 구독과 그 사용자가 받을 알림을 지웁니다(`app/crud/account_deletion.py`). 휴면 계정에는 보내지 않습니다.

---

## 9. 기존 규칙과의 관계

[도메인 이벤트](domain-events.ko.md)와 [실시간 전달](realtime-adapter.ko.md)의 규칙을 따릅니다.

| 규칙 | 알림에서 |
|---|---|
| 핸들러는 커밋 전에 같은 세션에서 돌고 DB 행만 바꿉니다 | 알림 핸들러는 장부 행만 씁니다. 발송은 커밋 뒤 `run_due()`가 합니다 |
| 커밋 후 큐 적재는 허용됩니다 | `kick` 항목만 적재합니다 |
| 핸들러 예외는 요청 전체를 rollback합니다 | 알림 핸들러는 조회와 장부 쓰기만 합니다 |
| 핸들러는 `owner_id`가 이벤트와 같은 리소스만 고칩니다 | **예외.** 장부 행의 `owner_id`는 받는 사람이고 도메인 행에서 읽습니다 |
| 한 drain에서 처리하는 이벤트는 10개까지입니다 (`MAX_DISPATCH_DEPTH`) | 타이머의 시각 변경은 `TimerExpiryChanged` 하나로 알립니다. 연결 Todo·Schedule 삭제로 타이머를 여럿 지우는 경로에는 이벤트를 더하지 않습니다 |
| 응답 전에 끝나야 하는 쓰기는 `CommittingSession`을 씁니다 | 알림을 만드는 쓰기 라우트(타이머 명령, 친구 요청·수락, 구독 등록)가 모두 씁니다 |
| SAVEPOINT 안에서는 커밋 후 큐에 적재하지 않습니다 | `schedule`과 `send_now`를 SAVEPOINT 안에서 부르지 않습니다 |

타이머의 실시간 동기화와 만료 처리는 알림과 무관하게 동작합니다. `run_due()`는 자기 동기 세션을 쓰고 도메인 이벤트를 내지 않습니다.

---

## 10. API, 설정, 테스트, 관측

### 10.1 API

| 메서드와 경로 | 설명 |
|---|---|
| `GET /v1/push/config` | 푸시 사용 여부와 VAPID 공개 키 |
| `PUT /v1/push/subscriptions` | 구독 등록 |
| `DELETE /v1/push/subscriptions` | 구독 삭제 |
| `POST /v1/push/test` | 내 모든 구독으로 시험 알림 전송 |
| `POST /internal/notifications/dispatch` | 보낼 시각이 된 알림 발송. 예약 서비스가 부르고, 공개 스키마에 넣지 않습니다 ([6.2절](#62-external)) |

본문과 응답은 [REST API](../api/rest-api.md)에 있습니다.

### 10.2 설정

| 변수 | 기본값 | 설명 |
|---|---|---|
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | (빈 값) | 하나라도 비어 있으면 푸시가 꺼집니다 |
| `APP_BASE_URL` | (빈 값) | 알림을 눌렀을 때 열 프런트 주소. 푸시를 켜면 필요합니다 |
| `PUSH_ENDPOINT_ALLOWED_HOSTS` | 주요 푸시 서버 | 구독 `endpoint`로 받는 호스트 |
| `PUSH_SUBSCRIPTION_LIMIT` | `20` | 사용자당 구독 수 |
| `NOTIFICATION_INSTANT_HOURLY_LIMIT` | `20` | 받는 사람마다 한 시간에 보내는 즉시 알림 수 |
| `NOTIFICATION_WAKER` | `inprocess` | `inprocess` 또는 `external` |
| `NOTIFICATION_WAKE_URL` | (빈 값) | `external`: 다음에 보낼 시각을 알릴 주소. 넣으면 `REALTIME_WORKER_*`와 `OIDC_ISSUER_URL`도 필요합니다 |
| `NOTIFICATION_DISPATCH_JWT_AUDIENCE`, `NOTIFICATION_DISPATCH_JWT_SUBJECTS` | (빈 값) | dispatch 토큰의 `aud`에 있어야 하는 값과 허용하는 `sub`(콤마 구분). `external`에서 알림을 보내려면 필요합니다 |
| `REALTIME_WORKER_CLIENT_ID`, `REALTIME_WORKER_CLIENT_SECRET`, `REALTIME_WORKER_AUDIENCE` | (빈 값) | wake 토큰을 받는 클라이언트 |

형식과 키 생성은 [설정](../getting-started/configuration.md#web-push)에 있습니다.

### 10.3 테스트

| 대상 | 위치 |
|---|---|
| 장부의 저장·취소·잡기·결과 기록 | `tests/domain/notification/test_ledger.py` |
| `kick` (가장 이른 시각으로 한 번, 취소와 rollback에는 없음) | `tests/domain/notification/test_kick.py` |
| `run_due()` (재시도, 끊긴 실행, 겹친 실행, 시간당 상한) | `tests/domain/notification/test_run_due.py` |
| 리졸버의 결정과 문구 | `tests/domain/notification/test_resolvers.py` |
| 타이머 전환표(5.3절)와 종료 알림의 발송 | `tests/domain/notification/test_timer_finished.py` |
| 종료 기준 시각 | `tests/domain/timer/test_end_reference_time.py` |
| 친구 요청·수락 알림 | `tests/test_friend_notifications_e2e.py` |
| Waker | `tests/wakeup/test_waker.py`, `tests/wakeup/test_external_waker.py`, `tests/test_notification_waker_lifespan.py` |
| dispatch 엔드포인트의 토큰 확인과 응답 | `tests/domain/notification/test_dispatch_endpoint.py` |
| `external` 모드의 타이머 명령부터 발송까지 | `tests/test_external_waker_e2e.py` |
| 전송 헤더·본문·응답 해석 | `tests/webpush/test_sender.py` |
| 구독 API와 정리 | `tests/test_push_subscriptions_e2e.py`, `tests/domain/push/test_service.py` |

전송은 `FakePushSender`(`tests/webpush/helpers.py`)로 바꾸고, 시각은 `now` 인자로 정합니다.

### 10.4 관측

- 로그의 `notification_*` 항목에 알림 `id`가 있어 예약부터 결과까지 따라갈 수 있습니다: `scheduled`, `changed`, `cancelled`, `claimed`, `rescheduled`, `skipped`(사유), `retry`·`sent`·`failed`(응답 상태).
- `notification_run`의 `overdue`는 보낼 시각이 5분 넘게 지난 `pending` 행의 수입니다. 계속 0보다 크면 깨우기나 발송이 밀리고 있는 것입니다.
- 푸시 서버로 보내지 못하면 `web_push_failed`가 남습니다.
- 예약 서비스에 시각을 알리지 못하면 `notification_wake_failed`가 남습니다.
- 알림이 오지 않은 이유는 장부 행의 `status`와 `last_error`로 확인합니다.

---

## 11. 알림 종류 추가

1. `NotificationKind`에 종류를 추가하고 5.1절 표의 값(키, 유효 시간, TTL, Urgency)을 정합니다. 사건이 일어난 즉시 보내는 종류면 `INSTANT_KINDS`에도 넣습니다.
2. 도메인이 사실 이벤트를 내게 하고, 알림 핸들러에서 `send_now`·`schedule`·`cancel` 중 하나를 부릅니다.
3. `@resolver(종류)`로 리졸버를 등록합니다. 원본을 다시 읽어 지금 보낼지와 문구를 정합니다.

`run_due()`, Waker, `PushSender`는 고치지 않습니다.
