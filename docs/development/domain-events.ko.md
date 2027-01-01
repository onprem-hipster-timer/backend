# 읽기/쓰기 분리 & 도메인 이벤트 아키텍처

> **상태**: 쓰기 경로 구현 완료 — Message Bus 인프라([#54](https://github.com/onprem-hipster-timer/backend/issues/54)),
> Todo↔Schedule 양방향 전파([#55](https://github.com/onprem-hipster-timer/backend/issues/55),
> [#44](https://github.com/onprem-hipster-timer/backend/issues/44) 해결,
> [#61](https://github.com/onprem-hipster-timer/backend/issues/61) 정책 포함).
> 읽기 경로(파트 1~3)는 미구현 · 추적: [#50](https://github.com/onprem-hipster-timer/backend/issues/50)
>
> 구현 모듈: `app/shared/{events,uow,messagebus}.py` · 이벤트: `app/domain/{todo,schedule,timer,friend}/events.py` ·
> 핸들러: `app/domain/{schedule,todo,timer,meeting,notification}/event_handlers.py` · 테스트: `tests/shared/test_messagebus.py`,
> `tests/domain/todo/test_projection_policy.py`, `tests/domain/schedule/test_backpropagation.py`,
> `tests/domain/timer/test_linked_timer_policy.py`, `tests/domain/timer/test_todo_status.py`,
> `tests/test_friend_notifications_e2e.py`, `tests/domain/notification/test_timer_finished.py`

이 문서는 읽기 경로와 쓰기 경로의 책임을 분리하고, 도메인 간 전파를 **외부 broker 없이** in-process Message Bus로 처리하기 위한 설계를 설명합니다. 대상 환경은 **단일 프로세스 · 단일 DB · 요청당 단일 세션 · 단일 트랜잭션 · 강한 일관성**입니다.

---

## 1. 배경

현재 구조에는 다음 결합 문제가 있습니다.

| 문제 | 현재 동작 | 영향 |
|------|-----------|------|
| 읽기가 commit 세션을 사용 | GET이 `get_db_transactional`을 사용. 조회 경로에서 ORM 객체를 건드리면 그대로 커밋된다 | 조회 메서드는 ORM을 변경하지 않아야 한다(아래 3.1). 세션을 read-only로 바꾸는 작업은 [#52](https://github.com/onprem-hipster-timer/backend/issues/52) |
| 도메인 간 직접 호출 | `TodoService` ↔ `ScheduleService`를 서로 직접 호출 | 강결합, 순환 import, 양방향 전파 누락 ([#44](https://github.com/onprem-hipster-timer/backend/issues/44)) |

목표는 **공개 동작(계약)을 바꾸지 않고 구현 결합도만 낮추는** 것입니다.

초기 마이그레이션 범위는 Todo/Schedule 전파와 read path 정리입니다. `TodoGroupService.delete_todo_group()`(목록의 Todo를 기본 목록으로 옮김)이나, Todo·Schedule 쓰기에서 기본 해야 할 일 목록을 만드는 `TodoGroupService.resolve_group_id()`처럼 다른 도메인 쓰기를 직접 호출하는 경로도 존재하지만, 이 문서의 초기 이벤트 카탈로그에는 포함하지 않고 후속 정리 범위로 둡니다.

---

## 2. 전체 그림

```mermaid
flowchart TD
    subgraph write["쓰기 경로 — 구현됨 · 한 세션/한 트랜잭션 (get_db_transactional)"]
        WReq[Router] --> WSvc["도메인 Service use-case"]
        WSvc --> WMut["도메인 상태 변경"]
        WMut --> WEvt["collect_event(session, event)<br/>session.info 큐에 적재"]
        WEvt --> WFlush["flush_and_dispatch_events()<br/>use-case 끝 — 응답 조립 전"]
        WFlush --> WBus["messagebus.handle()<br/>drain 루프 (§4.3)"]
        WBus --> WResp["Router: 응답 DTO 조립<br/>자동 생성 리소스 포함"]
        WResp --> WCommit["commit_with_events()<br/>안전망 drain 후 commit"]
    end
    WBus -. "핸들러 예외 전파" .-> WRB["rollback + clear_events"]
    WCommit -. "commit 실패" .-> WRB

    subgraph read["읽기 경로 — 계획 (파트 1~3 미구현)"]
        RReq[Router] --> RFac[Read Facade]
        RFac --> RQ["권한검증된 쿼리/조립"]
        RQ --> RDTO[Response DTO]
    end
```

- **쓰기**: 도메인 상태를 바꾼 뒤 이벤트를 수집하고, **응답을 조립하기 전에**(use-case 메서드 끝) 핸들러를 dispatch하여 자동 생성 리소스가 응답에 즉시 보이게 합니다. 모든 핸들러는 **같은 세션/트랜잭션**에서 실행되고, 하나라도 실패하면 전체 rollback + `clear_events`합니다. `commit_with_events`는 미처리 이벤트를 한 번 더 drain하는 안전망입니다.
- **읽기**: 현재는 라우터가 직접 조립합니다. read-only 세션 전환과 Read Facade 분리는 파트 1~3(§6)의 계획입니다.

---

## 3. 읽기 경로

### 3.1 read-only 세션

GET은 `get_db`(commit 없음, rollback만)를 사용합니다. 단, 다음은 read-only 전환 전에 정리해야 합니다.

- **Timer `elapsed_time`**: 조회 메서드는 ORM을 변경하지 않습니다. 조회 응답의 `elapsed_time`은 저장값이고, RUNNING 타이머의 현재 구간(`now - started_at`)은 클라이언트가 더합니다. 누적은 `pause_timer`/`stop_timer` 같은 **write transition**에서만 합니다(`_add_running_segment_to_elapsed`). 조회가 DB를 쓰지 않는다는 보장은 `tests/test_timers_read_no_write.py`가 지킵니다.
- **인증 parent dependency**: 모든 인증 라우터에 걸린 `get_current_user_synced`가 자체 `get_db_transactional` + 프로필 JIT sync를 엽니다. **auth-only 게이트**와 **profile-sync write 경로**로 분리해야 GET이 진짜 read-only가 됩니다.
- **해야 할 일 목록 전체**: `GET /v1/todos/groups`는 read-only 전환의 예외로, 쓰는 GET입니다. 기본 해야 할 일 목록이 없으면 만들고, 받은 기본 목록 `id`로 곧바로 Todo를 만들 수 있게 `CommittingSession`으로 응답 전에 커밋합니다.

!!! tip "쓰기 경로 구현이 읽기 전환에 주는 순풍"
    - [#52](https://github.com/onprem-hipster-timer/backend/issues/52): `get_db`의 rollback 경계에
      `clear_events`가 이미 들어가 있어(§4.5), GET이 실수로 이벤트를 수집해도 누수되지 않습니다.
      read-only 전환 시 이벤트 위생은 추가 조치 불필요.
    - [#53](https://github.com/onprem-hipster-timer/backend/issues/53): `TodoService`가 더는
      `ScheduleService`를 import하지 않아 계층 분리가 깨끗해졌고, status 자동 불변조건
      (`SCHEDULED` ⇔ 투영 존재)으로 Facade가 조립하는 데이터의 일관성이 보장됩니다.

### 3.2 Read Facade

라우터의 다중 리소스 조립 로직(`_build_timer_read_with_relations`, `_get_related_schedule_reads`)을 `app/application/read/*`(신규 레이어)로 옮깁니다. 라우터는 Facade 호출만 합니다.

!!! note "Facade가 전제해야 할 계약"
    "자동 생성 리소스가 응답에 즉시 보인다"는 계약(§2)은 각 쓰기 use-case 끝의
    `flush_and_dispatch_events` 타이밍에 의해 성립합니다. Facade는 서비스 메서드 반환 후의
    세션 상태를 신뢰하고 조립하면 됩니다.

!!! warning "권한 불변조건 (위반 시 정보 노출)"
    Read Facade는 raw CRUD/lazy load로 연관 리소스를 응답에 넣지 않습니다. 권한 판정은 `CurrentUser`에 강결합돼 있으므로, **연관 리소스마다** `try_get_schedule_read`/`get_*_with_access_check`로 개별 권한검증을 거칩니다. **부모 리소스 접근권한은 자식/연결 리소스 접근권한을 보장하지 않습니다** (공유 Timer를 봐도 연결 Schedule이 PRIVATE이면 숨김).

---

## 4. 쓰기 경로 — 도메인 이벤트 + Message Bus

### 4.1 이벤트

이벤트는 **발생한 도메인 사실**만 담는 불변 값 객체입니다.

```python
# app/shared/events.py
class EventOrigin(str, Enum):
    TODO = "todo"
    SCHEDULE = "schedule"
    TIMER = "timer"


@dataclass(frozen=True, kw_only=True)
class DomainEvent:
    owner_id: str
    origin: EventOrigin  # 이벤트를 촉발한 source 도메인

    def event_key(self) -> tuple: ...  # 타입 + 주요 식별자 (중복 dispatch 억제)


# app/domain/schedule/events.py — 실제 구현 예
@dataclass(frozen=True, kw_only=True)
class ScheduleTimeChanged(ScheduleEvent):  # ScheduleEvent가 schedule_id + event_key 제공
    """일정 시간이 변경됨 → source-linked·비반복 일정이면 Todo.deadline 역투영"""
```

!!! danger "payload 금지 사항"
    이벤트에 API DTO, ORM instance, response DTO, handler 이름, target service를 넣지 않습니다. **식별자와 도메인 사실만** 담습니다.

!!! tip "payload 최소화 원칙 (구현 채택)"
    핸들러는 이벤트의 식별자로 **같은 트랜잭션에서 현재 상태를 조회**해 투영하므로,
    대부분의 이벤트는 식별자만 운반합니다. 예외는 **dispatch 시점에 원본이 사라지는 사실**
    — `TodoDeleted.linked_schedule_ids`(FK SET NULL로 사후 조회 불가),
    `ScheduleDeleted.source_todo_id`, 클라이언트 정책(`policy`) 등 — 만 스냅샷으로 담습니다.

### 4.2 이벤트 보관 — 세션 스코프 수집

도메인 모델이 SQLModel ORM 클래스의 alias라, 엔티티에 `.events` 리스트를 직접 붙이면 SQLAlchemy 로드 시 초기화 문제가 생깁니다. 그래서 1차 구현은 **세션 스코프 수집**을 사용합니다.

| helper (`app/shared/uow.py`) | 역할 |
|------------------------------|------|
| `collect_event(session, event)` | `session.info`에 이벤트 적재 (직접 접근 금지, helper로만) |
| `drain_events(session)` | 수집된 이벤트를 꺼내 반환 |
| `clear_events(session)` | 이벤트 큐 비우기 |
| `flush_and_dispatch_events(session)` | `flush → drain/handle loop → flush` (commit 없음) |
| `commit_with_events(session)` | 위를 한 번 더 보장 후 commit |

!!! note "collect ≠ 발행 — 수집과 실행의 2박자 분리"
    `collect_event`는 큐에 `append`만 하고 **핸들러를 부르지 않습니다**. 실제 실행은
    use-case 메서드 끝의 `flush_and_dispatch_events`(→ `messagebus.handle`)가 담당합니다.
    통상의 "발행(publish)"이 이 코드에서는 **collect(적재) + dispatch(실행)** 두 박자로
    쪼개져 있는 것입니다. 분리 이유:

    1. **타이밍 제어** — dispatch를 "필드 반영 후 · 응답 조립 전"이라는 정확한 지점에
       고정합니다. collect가 즉시 핸들러를 부르면 `crud.update` 전의 옛 상태를 투영하게 됩니다.
    2. **캐스케이드 통합** — 핸들러가 실행 중 collect한 후속 이벤트를 같은 drain 루프가
       재수집(§4.3)할 수 있는 것은 수집과 실행이 분리돼 있기 때문입니다.

!!! important "`session.info`는 트랜잭션 aware가 아님"
    DB rollback이 돼도 `session.info`의 이벤트 큐는 자동으로 비워지지 않습니다. SAVEPOINT/내부 예외와 섞이면 이미 취소된 변경의 이벤트가 남을 수 있으므로, **rollback 경계에서 반드시 `clear_events(session)`**를 호출하고, **SAVEPOINT(`begin_nested`) 내부에서는 이벤트를 수집하지 않습니다** (§4.5).

### 4.3 Message Bus

```mermaid
flowchart TD
    Start["handle(events, session)"] --> Pop{"큐에 이벤트 남음?"}
    Pop -- "아니오" --> Done["종료 (flush 후 반환)"]
    Pop -- "예" --> Key{"event_key<br/>이미 처리됨?"}
    Key -- "예 (중복)" --> Pop
    Key -- "아니오" --> Depth{"총 처리 수<br/>MAX_DISPATCH_DEPTH 도달?"}
    Depth -- "예" --> Err["MaxDispatchDepthExceededError<br/>전파 → 전체 rollback"]
    Depth -- "아니오" --> Run["등록 순서대로 핸들러 실행<br/>예외는 삼키지 않고 전파"]
    Run --> Flush["session.flush()<br/>후속 핸들러가 앞선 변경 조회 가능"]
    Flush --> Recollect["drain_events()<br/>핸들러가 낳은 후속 이벤트를 큐에 추가"]
    Recollect --> Pop
```

```python
# app/shared/messagebus.py
def handle(events, session):
    queue = list(events)
    seen = set()
    depth = 0

    while queue:
        if depth > MAX_DISPATCH_DEPTH:
            raise RuntimeError("Max event dispatch depth exceeded")

        event = queue.pop(0)
        key = event_key(event)  # 타입 + 주요 식별자
        if key in seen:
            continue
        seen.add(key)

        for handler in HANDLERS[type(event)]:
            handler(event, session)          # 예외는 삼키지 않고 전파

        session.flush()                       # 후속 핸들러가 앞선 변경을 조회 가능
        queue.extend(drain_events(session))   # 핸들러가 낳은 후속 이벤트 재수집
        depth += 1
```

- `register(event_type)` 데코레이터로 consumer 모듈이 핸들러를 등록합니다. 누가 들을지는 **중앙 registry**가 정하며, 이벤트 발행자는 모릅니다.
- `register_handlers()`는 **idempotent**해야 합니다(앱 startup·테스트 fixture 양쪽에서 호출되므로). 테스트용 `reset_handlers()`도 제공합니다.

#### 등록 메커니즘

- **`HANDLERS`** (`dict[type[DomainEvent], list[Handler]]`): "이벤트 클래스 → 핸들러 리스트"
  라우팅 표. `handle`이 `HANDLERS.get(type(event), [])`로 조회해 등록 순서대로 실행하며,
  등록된 핸들러가 없는 이벤트는 조용히 통과합니다.
- **`@register`는 모듈 import 시점에 발화**합니다 — `register_handlers()`가
  `app/domain/*/event_handlers.py`를 import하는 순간 각 데코레이터가 실행되어 표가
  채워집니다. 함수 자체는 변형하지 않고(등록 부수효과만) 그대로 반환합니다.
- **`_KNOWN_REGISTRATIONS` (복구 장부)**: 파이썬 모듈 캐싱 때문에 재-import로는
  데코레이터가 재실행되지 않습니다. 따라서 `reset_handlers()` 후의 복구는 데코레이터
  발화 시 기록해 둔 등록 명세를 `register_handlers()`가 replay하는 방식으로 보장합니다.
  프로덕션에서는 startup 1회 등록 이후 replay가 no-op이며, 이 장부는 테스트 전용
  `reset_handlers()`를 "불러도 안전한 API"로 만드는 안전장치입니다
  (`tests/shared/test_messagebus.py::test_register_handlers_restores_after_reset`가 계약 고정).

### 4.4 cascade 무한루프 방지

`TodoDeadlineChanged → ScheduleTimeChanged → TodoDeadlineChanged` 같은 왕복 전파를 차단합니다.

- 이벤트 `origin` 필드 + `max_dispatch_depth` 상한 병행
- 보강: 동일 이벤트(타입+식별자) 중복 dispatch 방지

### 4.5 적용 범위와 안전 경계

이 메커니즘은 범용 이벤트 버스나 transactional outbox가 아니라
**"동기 트랜잭션 내 도메인 이벤트 투영 큐"**입니다. 안전 보장은
**동기 HTTP 요청 · 같은 DB 세션 · DB 행만 갱신하는 핸들러** 범위에
한정됩니다 — 이 범위 안에서는 핸들러 예외·commit 실패 시 투영 변경이
도메인 변경과 함께 원자적으로 rollback됩니다.

이벤트 drain/clear가 어느 진입점에서 보장되는지의 현황:

| 진입점 | commit | 이벤트 처리 | 상태 |
|--------|--------|-------------|------|
| REST 쓰기 (`get_db_transactional`) | `commit_with_events` | ✅ 안전망 drain 후 commit, 예외 시 rollback + `clear_events` | 구현됨 |
| REST 읽기 (`get_db`) | 없음 (항상 rollback) | ✅ rollback 경계에서 `clear_events` (누수 위생) | 구현됨 |
| WebSocket (`timers_ws.py`) | 없음 — 수신 전용이라 DB 세션을 열지 않음 | 해당 없음 | 타이머 명령은 REST (`CommittingSession`) |
| 알림 발송 (`app/domain/notification/dispatcher.py` `run_due`) | 자기 동기 세션을 맨 `session.commit()` | 해당 없음 — 알림과 구독 행만 바꾸고 이벤트를 발행하지 않음 | 구현됨 |
| AsyncSession (`get_async_db`, background tasks) | 맨 `await session.commit()` | ❌ **drain/clear 없음** — 이벤트 발행 금지 | async 이벤트가 필요해지면 별도 async UoW 설계 |

!!! danger "핸들러에 외부 부작용 금지"
    핸들러는 **commit 전에** 실행됩니다. 트랜잭션이 rollback돼도 외부 효과는
    취소할 수 없으므로, 핸들러에서 알림 발송·메시지 브로커·외부 HTTP 호출을
    하면 안 됩니다 — **DB 행 수정만** 허용됩니다. 예외로 커밋 후 큐
    (`enqueue_after_commit`, `app/shared/uow.py`)에 적재하는 것은 됩니다 — 항목은 루트
    커밋 뒤에만 나가고 rollback이면 버려집니다 (예: `app/domain/timer/event_handlers.py`의
    실시간 이벤트, `app/domain/notification/service.py`의 알림 발송 깨우기). commit 이후 실행이 보장돼야 하는 부작용이 필요해지면 transactional
    outbox로 확장합니다 (장기 방향,
    [#50](https://github.com/onprem-hipster-timer/backend/issues/50) 참조 문서).

!!! warning "SAVEPOINT 내부에서 이벤트 수집 금지"
    이벤트 큐는 중첩 트랜잭션(SAVEPOINT) rollback을 알지 못합니다.
    `begin_nested()` 블록 안에서 `collect_event`를 호출하면 savepoint가
    rollback돼도 취소된 변경의 이벤트가 큐에 남아 dispatch됩니다.
    savepoint 내부에서는 이벤트를 수집하지 않습니다 (필요해지면
    savepoint별 큐 checkpoint 구현이 선행돼야 함).

!!! note "`MAX_DISPATCH_DEPTH`의 실제 의미"
    이 상한은 재귀 "깊이"가 아니라 **한 drain 루프에서 처리하는 총 이벤트
    수**입니다. 한 요청이 정당하게 많은 이벤트를 발행하는 배치성 유스케이스가
    생기면 체인 깊이와 총량을 분리해야 합니다.

!!! danger "WS 경로에서 DB를 쓰게 되면"
    `/v1/ws/timers`는 수신 전용이고, 타이머 명령은 REST(`CommittingSession` → `commit_with_events`)로만
    들어옵니다. 그래서 타이머가 수집하는 `TimerCompleted`·`TimerCancelled`도 커밋 전에 dispatch됩니다.
    WS에서 다시 DB를 쓰게 되면 그 커밋이 `commit_with_events`를 타고 rollback 경계에서 `clear_events`를
    부르도록 먼저 맞춥니다([#49](https://github.com/onprem-hipster-timer/backend/issues/49)). 그렇지 않으면
    거기서 수집한 이벤트가 드레인 없이 커밋되고 조용히 유실됩니다.

### 4.6 핸들러의 권한 불변조건

이벤트 핸들러는 내부 projection이므로 사용자 권한 검증을 우회합니다. 대신 **owner 불변조건**을 강제합니다.

- 핸들러는 변경 대상의 `owner_id == event.owner_id`를 확인한 뒤에만 수정합니다.
- `current_user`를 요구하는 기존 Service를 그대로 호출하지 않고, `owner_id` 기반 lower-level operation을 사용합니다.
  예외로 Todo 상태를 타이머에 반영하는 핸들러는 소유자를 행위자로 만든 `TimerService`의
  `mark_completed`·`mark_cancelled`를 씁니다. 완료·취소(만료 확정, 경과 시간 확정, `pause_history`, 실시간 이벤트,
  `TimerCompleted`·`TimerCancelled` 수집)를 `stop_timer`·`cancel_timer`와 한 경로로 두기 위해서입니다.
  연결 해제와 `UNSCHEDULED`·`SCHEDULED` 반영의 `update`도 같은 `TimerService._materialize_expiry`로 만료를 먼저 확정합니다.
  이 메서드는 권한을 검증하지 않으므로 핸들러가 `owner_id`로 조회한 타이머만 넘깁니다.
- 예외로 알림 핸들러(`app/domain/notification/event_handlers.py`)가 만드는 `notification` 행의 `owner_id`는 행위자가 아니라
  **알림을 받는 사람**이라 `event.owner_id`와 다를 수 있습니다. 받는 사람은 이벤트 payload가 아니라 도메인 행(예: `friendship`의
  `addressee_id`·`requester_id`, 타이머의 `owner_id`)에서 읽습니다. 이 핸들러는 `notification` 행만 바꾸고 상대의 다른 리소스는 건드리지 않습니다.
- 자동 생성 리소스에 **visibility를 복사하지 않습니다** (생성 후 별도 `/visibility` API로 관리, 기본 PRIVATE).
- 삭제 핸들러는 `delete_visibility_by_resource` cleanup을 유지합니다(orphan visibility 방지).

---

## 5. 이벤트 카탈로그 (초기)

실제 모듈 간 전파가 필요한 것만 우선 정의합니다.

| 이벤트 | 상태 |
|--------|------|
| `TodoDeadlineSet/Changed/Removed`, `TodoLinkedToSchedule`, `TodoContentChanged`, `TodoTagsChanged`, `TodoDeleted` | ✅ 구현 (`app/domain/todo/events.py` → 핸들러 `app/domain/schedule/event_handlers.py`) |
| `ScheduleTimeChanged`, `ScheduleDeleted`, `ScheduleUnlinkedFromTodo`, `ScheduleCreatedWithTodoOption` | ✅ 구현 (`app/domain/schedule/events.py` → 핸들러 `app/domain/todo/event_handlers.py`) |
| `TodoDeleted`, `ScheduleDeleted` (연결 타이머) | ✅ 구현 (→ 핸들러 `app/domain/timer/event_handlers.py`) |
| `TodoStatusChanged` | ✅ 구현 (`app/domain/todo/events.py` → 핸들러 `app/domain/timer/event_handlers.py`) |
| `TimerCompleted`, `TimerCancelled` | ✅ 구현 (`app/domain/timer/events.py` → 핸들러 `app/domain/todo/event_handlers.py`) |
| `GuestDiscarded`, `GuestRenamed` | ✅ 발행 (`app/domain/guest/events.py`). 게스트를 받는 리소스가 핸들러를 등록한다 ([게스트 가이드](../guides/guest.ko.md)) |
| `GuestRenamed` | ✅ 구현 (→ 핸들러 `app/domain/meeting/event_handlers.py`, 게스트 참여자의 표시 이름) |
| `FriendRequestSent`, `FriendshipAccepted` | ✅ 구현 (`app/domain/friend/events.py` → 핸들러 `app/domain/notification/event_handlers.py`, 상대에게 보내는 푸시 알림) |
| `TimerExpiryChanged`, `TimerCompleted`, `TimerCancelled` | ✅ 구현 (`app/domain/timer/events.py` → 핸들러 `app/domain/notification/event_handlers.py`, 소유자에게 보내는 타이머 종료 알림) |

!!! note "반복 일정 × source_todo (결정)"
    마감은 시점이므로 그 투영이 반복 시리즈가 되는 것 자체가 모순 — source-linked
    Schedule의 반복 전환은 `source_todo_policy` 없이는 422이고, 정책과 함께 요청하면
    **자동으로 연결을 해제**(`ScheduleUnlinkedFromTodo`)한 뒤 적용됩니다.
    역투영 핸들러의 반복 일정 제외 가드는 이제 방어선(defense-in-depth)입니다.
    반복 시리즈 소진으로 원본이 자동 삭제되는 경로(recurring_service)는 클라이언트에게
    물을 수 없어 `KEEP_DEADLINE` 고정으로 `ScheduleDeleted`를 발행하고 접근권한
    cleanup을 수행합니다. 연결 타이머도 같은 이유로 정책이 없으면 `UNLINK`입니다.

- `TodoContentChanged`: 제목·설명 변경의 투영 반영 (기존에는 전파 자체가 없던 공백)
- `TodoDeadlineRemoved`/`TodoDeleted`는 클라이언트가 지정한 `linked_schedule_policy`(`delete`|`unlink`)를 payload로 운반 ([#61](https://github.com/onprem-hipster-timer/backend/issues/61))
- `ScheduleDeleted`/`ScheduleUnlinkedFromTodo`는 클라이언트가 지정한 `source_todo_policy`(`clear_deadline`|`keep_deadline`)를 운반
- `TodoLinkedToSchedule`은 Todo를 기존 일정에 연결할 때(`schedule_id`) 발행 — 연결 가능 여부(내 일정, 다른 Todo와 연결 안 됨, 반복 아님)와 잠금은 발행 전에 `ScheduleService.get_linkable_schedule`이 끝내고, schedule 핸들러는 그 Todo의 다른 연결 일정에 `linked_schedule_policy`를 적용한 뒤 `source_todo_id`만 씁니다. 일정의 다른 필드는 바꾸지 않습니다
- `ScheduleCreatedWithTodoOption`은 발행 전에 소유 확인과 기본 목록 결정을 마친 `todo_group_id`를 운반 — todo 핸들러는 그 값으로 Todo를 만들 뿐 목록을 다시 검사하지 않습니다
- `TodoDeleted`는 삭제 전 스냅샷한 `linked_schedule_ids`를 운반 (`source_todo_id`가 `ondelete=SET NULL`이라 삭제 flush 후에는 조회 불가)
- `TodoDeleted`/`ScheduleDeleted`는 삭제 전 스냅샷한 `linked_timer_ids`(`TimerSession.todo_id`·`schedule_id`도 `ondelete=SET NULL`)와 클라이언트가 지정한 `linked_timer_policy`(`delete`|`unlink`)를 운반. `TodoDeleted`는 연결 투영이 없어도 항상 발행
- 투영을 지우는 schedule 핸들러는 연결 타이머를 위해 `ScheduleDeleted(origin=TODO, 정책 없음)`를 수집 — 타이머 핸들러는 일정 연결만 해제하고, todo 핸들러는 origin 가드로 무시
- `TodoStatusChanged`는 status가 실제로 바뀔 때마다 하나 수집됩니다 — `update_todo`의 명시 전이와 자동 전이(마감 설정·제거), todo 핸들러의 전이(투영 삭제·반복 전환의 플래그 해제, 타이머 완료·취소). 타이머 핸들러는 그 Todo의 RUNNING·PAUSED 타이머를 `DONE`이면 완료, `CANCELLED`면 취소하고, `UNSCHEDULED`·`SCHEDULED`면 바꾸지 않고 `updated_at`만 갱신해 `timer.updated`(`update`)를 보냅니다. 어느 쪽이든 만료된 타이머는 먼저 만료를 확정해 `expire`가 앞섭니다
- `TimerCompleted`·`TimerCancelled`는 `stop_timer`·`cancel_timer`와 위 타이머 핸들러가 수집하고, todo 핸들러가 연결 Todo를 `DONE`·`CANCELLED`로 바꿉니다. **이미 `DONE`·`CANCELLED`인 Todo면 아무것도 하지 않습니다(터미널 상태 no-op)** — 그래서 Todo `DONE` → 타이머 완료 → `TimerCompleted`에서, 타이머 완료 → Todo `DONE` → `TodoStatusChanged` → 같은 Todo의 다른 타이머 완료 → `TimerCompleted`에서 연쇄가 멈춥니다
- 이 연쇄는 활성 타이머마다 이벤트가 하나씩 늘어 `MAX_DISPATCH_DEPTH`(총 10개)를 함께 씁니다. 한 Todo에 활성 타이머가 아홉 개를 넘으면 상한에 걸립니다
- `FriendRequestSent`·`FriendshipAccepted`는 `friendship_id`만 운반하고 `owner_id`는 행위자(요청한 사람, 수락한 사람)입니다. 알림 핸들러는 요청이면 `addressee_id`, 수락이면 `requester_id`에게 보낼 `notification` 행을 만듭니다. 푸시가 꺼져 있거나 받는 사람에게 푸시 구독이 없으면 만들지 않습니다. 발송은 커밋 뒤 `run_due`가 하고, 보내기 직전에 `friendship`을 다시 읽어 취소·거절·삭제된 요청은 보내지 않습니다
- `TimerExpiryChanged`는 `create_timer`·`pause_timer`·`resume_timer`·`update_timer`·`delete_timer`가 수집하고 `timer_id`만 운반합니다. 알림 핸들러는 이 이벤트와 `TimerCompleted`·`TimerCancelled`를 모두 같은 함수(`sync_timer_finished`)로 처리합니다 — 타이머의 현재 행에서 종료 기준 시각을 구해, 있으면 그 시각으로 종료 알림을 예약하고 없으면 지웁니다. 이미 만료된 타이머의 `pause_timer`는 만료만 확정하므로 수집하지 않습니다. 연결 Todo·Schedule 삭제로 타이머를 지우는 경로도 `MAX_DISPATCH_DEPTH`를 쓰지 않게 수집하지 않고, 남은 알림은 보내기 직전에 타이머를 다시 읽어 건너뜁니다 ([푸시 알림](notification.ko.md))

### 5.0 전파 토폴로지

발행자는 Service, 수신자는 상대 도메인의 `event_handlers`입니다 — **핸들러는 받는 쪽
도메인에 삽니다** ("변환 책임은 받는 쪽"). 두 도메인을 잇는 것은 런타임의 `HANDLERS`
표뿐이라 발행자와 수신자 사이에 코드 의존이 없고, 새 구독자가 필요하면 수신 도메인에
`@register` 핸들러 하나를 추가하면 됩니다 — **발행자는 무변경**입니다.

핸들러는 대상 행을 **직접 수정하고 이벤트를 발행하지 않으므로** 반대 방향이 재발화하지
않습니다 — 왕복(A→B→A)은 구조적으로 차단되고, origin 가드는 이중 안전장치입니다.
예외는 둘입니다. 투영 삭제가 수집하는 `ScheduleDeleted(origin=TODO)`는 todo 핸들러가
origin 가드로 무시하고 타이머 핸들러만 처리합니다. Todo↔타이머 상태는 todo 핸들러가 status를
바꾸면 `TodoStatusChanged`를, 타이머 핸들러가 완료·취소하면 `TimerCompleted`·`TimerCancelled`를
수집하고, 터미널 상태 no-op(§5)에서 멈춥니다.

```mermaid
flowchart LR
    TS["TodoService<br/>(발행)"] -->|"TodoDeadlineSet / Changed / Removed(policy)<br/>TodoContentChanged · TodoTagsChanged<br/>TodoDeleted(schedule_ids·policy 스냅샷)"| SH["schedule/event_handlers<br/>단일 투영 유지 · 길이 보존<br/>없으면 재생성 · 태그 full-replace"]
    SH -->|"직접 수정 — 이벤트 미발행"| SDB[("schedule 행")]

    SS["ScheduleService<br/>(발행)"] -->|"ScheduleTimeChanged<br/>ScheduleDeleted(policy·스냅샷)<br/>ScheduleUnlinkedFromTodo(policy)<br/>ScheduleCreatedWithTodoOption"| TH["todo/event_handlers<br/>가드: origin==TODO skip<br/>반복 일정 제외 · 터미널 상태 미덮음"]
    TH -->|"직접 수정 — status 전이만 TodoStatusChanged"| TDB[("todo 행")]

    TS -->|"TodoDeleted(timer_ids·linked_timer_policy)<br/>TodoStatusChanged"| MH["timer/event_handlers<br/>정책 없으면 422<br/>origin==TODO 투영 삭제는 일정 연결만 해제<br/>Todo 상태: 완료·취소 또는 update"]
    SS -->|"ScheduleDeleted(timer_ids·linked_timer_policy)"| MH
    SH -->|"투영 삭제 시 ScheduleDeleted(origin=TODO)"| MH
    MH -->|"직접 수정 + 커밋 후 실시간 이벤트"| MDB[("timer 행")]

    MS["TimerService<br/>(발행)"] -->|"TimerCompleted · TimerCancelled"| TH
    TH -->|"TodoStatusChanged"| MH
    MH -->|"완료·취소 시 TimerCompleted · TimerCancelled"| TH

    MS -->|"TimerExpiryChanged<br/>TimerCompleted · TimerCancelled"| NH["notification/event_handlers<br/>종료 알림 예약 또는 취소"]
    MH -->|"완료·취소 시 TimerCompleted · TimerCancelled"| NH
    FS["FriendService<br/>(발행)"] -->|"FriendRequestSent · FriendshipAccepted"| NH
    NH -->|"직접 수정 — 발송은 커밋 뒤"| NDB[("notification 행")]
```

### 5.1 필드 소유권 (source of record)

핸들러 스펙은 이 표에서 도출됩니다. 수신 핸들러는 이벤트의 식별자로 **같은 트랜잭션에서 현재 상태를 조회**해 소유 필드만 투영합니다(전체 상태 덮어쓰기 금지).

| 논리 필드 | 원본 | 전파 규칙 |
|-----------|------|-----------|
| 제목·설명 | **Todo** | Todo→Schedule 항상 반영 (`TodoContentChanged`) |
| 마감 시점 | Todo.deadline ⇔ Schedule.start_time | **양방향** (origin 가드) |
| 일정 길이 (end−start) | **Schedule** | 전파 안 함. deadline 변경 시 start만 이동, 길이 보존. 생성 시 초기값 1시간 |
| 태그 | **Todo** | full-replace Todo→Schedule (일정 태그는 할일 태그의 투영 — 계약) |
| 상태 | 연동 유무 플래그 (파생) | `UNSCHEDULED`/`SCHEDULED`는 연결 투영 존재에서 파생 — 미지정 시 자동 계산, **명시 값이 실제 연동 상태와 불일치하면 422** (거짓 플래그 불가, 재오픈은 일치 값으로). `DONE`/`CANCELLED`만 사용자 상태 (자동화 미덮음 — 타이머 완료·취소는 터미널이 아닌 Todo만 바꿈). 플래그 갱신은 핸들러 직접 쓰기이고, status 전이마다 `TodoStatusChanged`를 하나 수집 (연결 타이머용) |
| 수명주기 (Todo발) | **클라이언트 정책** | `linked_schedule_policy`(`delete`\|`unlink`) — 서버 기본값 없음, **연결 투영이 있을 때만 필수** ([#61](https://github.com/onprem-hipster-timer/backend/issues/61)) |
| 수명주기 (Schedule발) | **클라이언트 정책** | 투영의 삭제·반복 전환 시 `source_todo_policy`(`clear_deadline`\|`keep_deadline`) — 서버 기본값 없음, source-linked일 때만 필수. 어느 쪽이든 연동 플래그는 해제 |
| 수명주기 (타이머) | **클라이언트 정책** | Todo·Schedule 삭제 시 `linked_timer_policy`(`delete`\|`unlink`) — 서버 기본값 없음, 연결 타이머가 있을 때만 필수. Todo발 투영 삭제는 묻지 않고 일정 연결만 해제, 삭제되는 Todo에도 연결된 타이머는 Todo 정책만 따름 |
| 연결(source_todo_id) | **전용 흐름 전유** | 공개 Schedule Create/Update에 실으면 **422 거절** (조용한 무시 금지). '할일당 투영 1개'는 DB partial unique index가 최종 보장 (마이그레이션 `c4d7e8f1a2b3`) |
| 완료 상태 (Todo ↔ 타이머) | **양방향** | 타이머 완료·취소 → 연결 Todo `DONE`·`CANCELLED` (`TimerCompleted`·`TimerCancelled`). Todo status 전이 → 그 Todo의 RUNNING·PAUSED 타이머: `DONE` 완료, `CANCELLED` 취소, `UNSCHEDULED`·`SCHEDULED`는 `updated_at`만 갱신하고 `timer.updated`(`update`) (`TodoStatusChanged`). 이미 `DONE`·`CANCELLED`인 Todo는 바꾸지 않음 (터미널 상태 no-op). Schedule 상태 전파는 미정 ([#62](https://github.com/onprem-hipster-timer/backend/issues/62)) |

!!! note "source of truth"
    Todo `deadline`이 원본, Schedule `start_time`은 그 투영입니다. `ScheduleTimeChanged`는 **`source_todo_id`가 있는(=Todo가 만든) Schedule**에 한해 Todo로 역전파하고, `origin`이 Todo면 다시 전파하지 않습니다.

!!! note "수명주기 정책 (확정·구현됨) — 양방향 대칭"
    투영 관계가 끊어지는 모든 경우에 클라이언트가 처리를 명시합니다 (서버 기본값 없음,
    대상이 있을 때만 필수):

    - **Todo발** (마감 취소, Todo 삭제): `linked_schedule_policy` — `delete`(투영 삭제 +
      visibility cleanup) | `unlink`(일반 일정으로 보존)
    - **Schedule발** (투영 삭제, 반복 전환): `source_todo_policy` — `clear_deadline`
      (Todo 마감도 제거) | `keep_deadline`(마감 유지). 어느 쪽이든 Todo는 유지되고
      연동 플래그만 해제 (터미널 상태 보호)
    - **연결 타이머** (Todo 삭제, Schedule 삭제): `linked_timer_policy` — `delete`(타이머
      삭제 + visibility cleanup) | `unlink`(독립 타이머로 보존, 실행 상태 유지)

---

## 6. 단계별 적용

| 파트 | 내용 | 이슈 | 상태 |
|------|------|------|------|
| 1 | 읽기가 DB를 바꾸는 문제 수정 (Timer `elapsed_time`) | [#51](https://github.com/onprem-hipster-timer/backend/issues/51) | ✅ 완료 |
| 2 | GET을 진짜 read-only로 (인증 의존성 분리 포함) | [#52](https://github.com/onprem-hipster-timer/backend/issues/52) | 미착수 |
| 3 | 읽기 조립을 Read Facade로 | [#53](https://github.com/onprem-hipster-timer/backend/issues/53) | 미착수 |
| 4 | 이벤트 버스를 테스트로 고정 | [#54](https://github.com/onprem-hipster-timer/backend/issues/54) | ✅ 완료 |
| 5 | Todo/Schedule 직접 호출을 이벤트로 이전 (양방향) | [#55](https://github.com/onprem-hipster-timer/backend/issues/55) | ✅ 완료 |
| 6 | WebSocket을 같은 commit/rollback 규칙으로 — **버스 도입으로 스코프 추가**: WS 커밋 → `commit_with_events`, rollback 경계 → `clear_events` (§4.5 유실 함정) | [#49](https://github.com/onprem-hipster-timer/backend/issues/49) | 미착수 |

각 파트는 **기존 테스트 그린 유지**가 1차 게이트입니다. 특히 `tests/test_shared_resource_filtering.py`(부모 공유/자식 PRIVATE 은닉)는 Read Facade 이전 후에도 통과해야 합니다.

---

## 7. 새 이벤트/핸들러 추가 가이드

1. **이벤트 정의** — 발행 도메인의 `app/domain/<domain>/events.py`에 `DomainEvent`
   서브클래스를 추가합니다. frozen dataclass, `kw_only=True`, payload는 식별자 +
   사라지는 사실만(§4.1). `event_key()`가 주요 식별자를 포함하는지 확인합니다.
2. **발행** — 서비스 use-case에서 상태 변경 후 `collect_event(self.session, 이벤트)`,
   메서드 끝에서 `flush_and_dispatch_events(self.session)`. 응답 조립 전에 dispatch돼야
   자동 생성 리소스가 응답에 보입니다(§2).
3. **핸들러** — 수신 도메인의 `app/domain/<domain>/event_handlers.py`에
   `@register(이벤트타입)` 함수 추가. 시그니처 `(event, session)`, owner 불변조건 확인,
   low-level 연산 사용, 직접 쓰기는 이벤트 미발행(§4.6, §5.1). 예외로 Todo status 전이는
   `TodoStatusChanged`를 수집합니다(§5).
   **DB 행 수정만 허용** — 알림·브로커·외부 HTTP 등 외부 부작용 금지(§4.5).
4. **등록 배선** — 새 `event_handlers.py` 모듈이면
   `app/shared/messagebus.py::register_handlers()`에 lazy import 한 줄 추가.
   (앱 lifespan과 테스트 conftest가 이 함수를 공유하므로 다른 배선은 불필요)
5. **테스트** — 행동을 테스트명으로 고정(red→green). 왕복 가능성이 있으면
   origin 가드/구조적 차단을 함께 검증. 버스 자체 동작은 `tests/shared/test_messagebus.py`가
   이미 커버하므로 재검증하지 않습니다.
6. **주의** — WS에서 DB를 쓰는 경로를 만든다면 §4.5 확인
   ([#49](https://github.com/onprem-hipster-timer/backend/issues/49) 선행 필요).

---

## 8. 참고

- [Cosmic Python — Events and the Message Bus](https://www.cosmicpython.com/book/chapter_08_events_and_message_bus.html)
- [SQLAlchemy — ORM/Session Events](https://docs.sqlalchemy.org/en/20/orm/session_events.html)
- 관련 가이드: [Todo](../guides/todo.md), [Visibility](../guides/visibility.md), [WebSocket](../api/websocket.md)
