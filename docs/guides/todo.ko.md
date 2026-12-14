# Todo API 가이드 (프론트엔드 개발자용)

> **최종 업데이트**: 2026-01-11

## 개요

이 API는 **Todo**, **Schedule**, **Tag**를 관리하는 기능을 제공합니다.

### 핵심 개념

| 개념 | 설명 |
|------|------|
| **Todo** | 할 일 항목. 독립적인 엔티티로 존재합니다. |
| **TodoGroup** | 해야 할 일 목록. Todo를 담는 목록으로, Todo는 반드시 하나의 해야 할 일 목록에 속합니다. 사용자마다 지울 수 없는 기본 목록이 하나 있습니다. |
| **Schedule** | 캘린더 일정. Todo에 deadline이 있으면 자동으로 생성됩니다. |
| **TagGroup** | 태그 그룹. 태그를 묶는 그룹이며, Todo가 속하는 그룹이 아닙니다. |
| **Tag** | 세부 분류용 태그. TagGroup에 속하며, Todo/Schedule에 연결할 수 있습니다. |

### Todo와 Schedule의 관계

```mermaid
flowchart LR
    subgraph Todo
        T1["title: 회의 준비"]
        T2["deadline: 2024-01-20T10:00:00Z"]
        T3["todo_group_id: 업무"]
        T4["tags: [중요, 회의]"]
    end

    subgraph Schedule["Schedule (자동 생성)"]
        S1["title: 회의 준비"]
        S2["start_time: 2024-01-20T10:00:00Z"]
        S3["end_time: 2024-01-20T11:00:00Z"]
        S4["source_todo_id: Todo의 ID"]
        S5["tags: [중요, 회의]"]
    end

    T2 -->|"deadline이 있으면<br/>자동 생성"| S2
    T4 -.->|"태그 복사"| S5
```

---

## 데이터 모델

### Todo

```typescript
interface Todo {
  id: string;              // UUID
  title: string;           // 제목
  description?: string;    // 설명 (선택)
  deadline?: string;       // 마감일시 (ISO 8601, 선택)
  todo_group_id: string;   // 소속 해야 할 일 목록 ID
  parent_id?: string;      // 부모 Todo ID (트리 구조용, 선택)
  status: TodoStatus;      // 상태
  created_at: string;      // 생성일시
  tags: Tag[];             // 연결된 태그 목록
  schedules: Schedule[];   // 연관된 Schedule 목록
  include_reason: TodoIncludeReason; // 목록에 포함된 이유 (항상 포함)
}

type TodoStatus = 
  | "UNSCHEDULED"  // 일정 미지정
  | "SCHEDULED"    // 일정 지정됨
  | "DONE"         // 완료
  | "CANCELLED";   // 취소됨

// UNSCHEDULED/SCHEDULED는 **연동 유무 플래그** — 연결 일정 존재에서 파생됩니다.
//   미지정 시 자동 계산: deadline 설정 → SCHEDULED / 연결 소멸 → UNSCHEDULED
//   명시 전송 시 실제 연동 상태와 불일치하면 422 (거짓 플래그 불가)
//   DONE/CANCELLED만 사용자가 자유롭게 정하는 상태 (자동화가 덮지 않음)
//   재오픈: 연동이 있으면 SCHEDULED, 없으면 UNSCHEDULED로 전송

type TodoIncludeReason =
  | "MATCH"     // 필터 조건에 직접 매칭된 Todo (또는 필터 미사용 시)
  | "ANCESTOR"; // 필터에 매칭된 Todo의 조상이라서 포함된 Todo
```

### Schedule

```typescript
interface Schedule {
  id: string;               // UUID
  title: string;            // 제목
  description?: string;     // 설명 (선택)
  start_time: string;       // 시작 시간 (ISO 8601)
  end_time: string;         // 종료 시간 (ISO 8601)
  recurrence_rule?: string; // 반복 규칙 (RRULE 형식, 선택)
  recurrence_end?: string;  // 반복 종료일 (선택)
  parent_id?: string;       // 반복 일정 원본 ID (가상 인스턴스인 경우)
  source_todo_id?: string;  // 연결된 Todo ID (Todo에서 생성된 경우)
  state: ScheduleState;     // 상태
  created_at: string;       // 생성일시
  tags: Tag[];              // 연결된 태그 목록
}

type ScheduleState = "PLANNED" | "IN_PROGRESS" | "COMPLETED";
```

### TodoGroup

```typescript
interface TodoGroup {
  id: string;            // UUID
  name: string;          // 목록 이름
  color: string;         // 색상 코드 (#RRGGBB)
  description?: string;  // 설명 (선택)
  is_default: boolean;   // 기본 목록 여부 (읽기 전용)
  created_at: string;
  updated_at: string;
}
```

### TagGroup & Tag

```typescript
interface TagGroup {
  id: string;                        // UUID
  name: string;                      // 그룹명
  color: string;                     // 색상 코드 (#RRGGBB)
  description?: string;              // 설명 (선택)
  goal_ratios?: Record<string, number>; // 태그별 목표 비율 (선택)
  created_at: string;
  updated_at: string;
  tags: Tag[];                       // 그룹에 속한 태그 목록
}

interface Tag {
  id: string;           // UUID
  name: string;         // 태그명
  color: string;        // 색상 코드 (#RRGGBB)
  description?: string; // 설명 (선택)
  group_id: string;     // 소속 그룹 ID
  created_at: string;
  updated_at: string;
}
```

---

## REST API

### Base URL

```
/v1
```

### Todo API

#### Todo 생성

```http
POST /v1/todos
Content-Type: application/json

{
  "title": "회의 준비",
  "description": "프레젠테이션 자료 준비",
  "todo_group_id": "990e8400-e29b-41d4-a716-446655440004",
  "tag_ids": ["660e8400-e29b-41d4-a716-446655440001"],
  "deadline": "2024-01-20T10:00:00Z",
  "parent_id": null,
  "status": "UNSCHEDULED"
}
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `title` | string | ✅ | Todo 제목 |
| `description` | string | ❌ | 설명 |
| `todo_group_id` | UUID | ❌ | 소속 해야 할 일 목록 ID. 없으면 기본 목록에 들어갑니다. 내 해야 할 일 목록이 아니면 `404` |
| `tag_ids` | UUID[] | ❌ | 연결할 태그 ID 목록 |
| `deadline` | datetime | ❌ | 마감일시 (있으면 Schedule 자동 생성) |
| `schedule_id` | UUID | ❌ | 연결할 기존 내 Schedule ID. 새 Schedule을 만들지 않고 이 Schedule을 연결하며, `deadline`은 그 Schedule의 `start_time`이 됩니다. `deadline`과 함께 보내면 `422` ([기존 Schedule 연결](#기존-schedule-연결)) |
| `parent_id` | UUID | ❌ | 부모 Todo ID (트리 구조) |
| `status` | string | ❌ | 미지정 시 자동 계산 (`deadline`이나 `schedule_id`가 있으면 `SCHEDULED`, 없으면 `UNSCHEDULED`). 명시 시 실제 연동 상태와 불일치하면 `422` |

**응답 (201 Created):**

```json
{
  "id": "770e8400-e29b-41d4-a716-446655440002",
  "title": "회의 준비",
  "description": "프레젠테이션 자료 준비",
  "deadline": "2024-01-20T10:00:00Z",
  "todo_group_id": "990e8400-e29b-41d4-a716-446655440004",
  "parent_id": null,
  "status": "UNSCHEDULED",
  "created_at": "2024-01-15T09:00:00Z",
  "include_reason": "MATCH",
  "tags": [
    {
      "id": "660e8400-e29b-41d4-a716-446655440001",
      "name": "중요",
      "color": "#FF0000",
      "group_id": "550e8400-e29b-41d4-a716-446655440000"
    }
  ],
  "schedules": [
    {
      "id": "880e8400-e29b-41d4-a716-446655440003",
      "title": "회의 준비",
      "start_time": "2024-01-20T10:00:00Z",
      "end_time": "2024-01-20T11:00:00Z",
      "source_todo_id": "770e8400-e29b-41d4-a716-446655440002",
      "state": "PLANNED",
      "tags": [...]
    }
  ]
}
```

#### Todo 목록 조회

```http
GET /v1/todos
GET /v1/todos?todo_group_ids=uuid1&todo_group_ids=uuid2
GET /v1/todos?tag_ids=uuid1&tag_ids=uuid2
GET /v1/todos?status=SCHEDULED&deadline_start=2024-01-08T00:00:00Z&deadline_end=2024-01-15T00:00:00Z
```

| 파라미터 | 타입 | 설명 |
|---------|------|------|
| `todo_group_ids` | UUID[] | `todo_group_id`가 해당 해야 할 일 목록인 Todo만 조회 |
| `tag_ids` | UUID[] | 지정된 태그를 **모두** 포함한 Todo만 조회 (AND 방식) |
| `status` | TodoStatus[] | 이 상태 중 하나인 Todo만 조회. 모르는 값은 `422` |
| `deadline_start` | datetime | 마감이 이 시각 이후(포함)인 Todo만 조회 |
| `deadline_end` | datetime | 마감이 이 시각 이전(미포함)인 Todo만 조회 |

마감 구간은 반열린 구간 `[deadline_start, deadline_end)`입니다. 시간대가 없는 값은 UTC로 읽습니다.

`deadline_start`나 `deadline_end`를 주면 마감이 없는 Todo는 빠집니다.

!!! note "필터링 시 트리(orphan) 처리"
    - `tag_ids`, `status`, `deadline_start`, `deadline_end`로 필터링하면, **매칭된 Todo + 그 Todo의 모든 조상(ancestor)** 을 함께 반환합니다. 매칭은 준 필터를 모두 만족하는 것입니다.
    - 이때 각 Todo에는 `include_reason`이 항상 포함됩니다.
        - 매칭된 Todo: `include_reason = "MATCH"`
        - 조상 Todo: `include_reason = "ANCESTOR"`
    - 이 필터를 사용하지 않으면, 반환되는 모든 Todo는 `include_reason = "MATCH"` 입니다.
    - 공유받은 Todo(`scope=shared`)는 매칭된 것만 반환합니다.

!!! note "정렬 규칙 (백엔드 기본 정렬)"
    - status 순서: `UNSCHEDULED` → `SCHEDULED` → `DONE` → `CANCELLED`
    - 같은 status 내에서는:
        - deadline이 있는 항목이 먼저 (null은 뒤)
        - deadline 오름차순
        - created_at 내림차순

!!! warning "트리 무결성 (백엔드 보장)"
    - `parent_id`는 존재하는 Todo여야 합니다. (없으면 400)
    - 자기 자신을 부모로 설정할 수 없습니다. (400)
    - 부모/자식 Todo의 `todo_group_id`는 반드시 같아야 합니다. (400)
    - 순환 참조(cycle)를 만들 수 없습니다. (400)

#### Todo 단건 조회

```http
GET /v1/todos/{todo_id}
```

Todo가 없거나 접근할 수 없으면 같은 `404` `TodoNotFoundError`입니다. `/v1/todos/{todo_id}/timers`, `/v1/todos/{todo_id}/timers/active`도 같고, 수정·삭제는 소유자만 할 수 있어 다른 사용자의 Todo면 공유 여부와 상관없이 같은 `404`입니다([공개 범위 가이드](./visibility.ko.md#접근-제어-규칙)).

#### Todo 수정

```http
PATCH /v1/todos/{todo_id}
Content-Type: application/json

{
  "title": "수정된 제목",
  "deadline": "2024-01-25T14:00:00Z",
  "tag_ids": ["tag-uuid-1", "tag-uuid-2"],
  "status": "SCHEDULED"
}
```

!!! warning "주의"
    **deadline 변경 시 동작:**
    - deadline 추가: 새 Schedule 생성 (태그도 복사)
    - deadline 변경: 기존 Schedule의 시작 시간 이동 (사용자가 조정한 일정 길이는 보존, 투영이 없으면 재생성)
    - deadline 제거 (null): `linked_schedule_policy` **필수** — 아래 참조

!!! danger "deadline 제거 시 `linked_schedule_policy` (#61)"
    `deadline: null`을 명시하는 요청은 **연결 Schedule이 있는 경우** 처리 방식을 반드시
    함께 지정해야 합니다. **서버 기본값은 없으며**, 연결이 있는데 누락하면 `422`를
    반환합니다. 연결이 없으면 생략할 수 있습니다.

    ```json
    { "deadline": null, "linked_schedule_policy": "delete" }
    ```

    | 값 | 동작 |
    |----|------|
    | `delete` | 연결 Schedule 삭제 (접근권한 설정도 함께 정리). 그 일정에 걸린 타이머는 `schedule_id`만 해제됩니다 |
    | `unlink` | 연결만 해제 (`source_todo_id` → NULL). Schedule은 일반 일정으로 유지되어 메모·태그·공유 설정이 보존됩니다 |

#### 기존 Schedule 연결

이미 있는 Schedule을 Todo의 마감 일정으로 쓰려면 `deadline` 대신 `schedule_id`를 보냅니다. `deadline`을 보내면 Schedule이 하나 더 생깁니다.

```http
PATCH /v1/todos/{todo_id}
Content-Type: application/json

{ "schedule_id": "880e8400-e29b-41d4-a716-446655440003" }
```

- Todo의 `deadline`은 그 Schedule의 `start_time`이 되고, `status`는 `SCHEDULED`가 됩니다. `DONE`·`CANCELLED`면 그대로입니다.
- 연결할 때 Schedule의 제목·설명·태그·시간·공개 범위는 바뀌지 않습니다.
- 연결한 뒤에는 `deadline`으로 만든 Schedule과 똑같이 동작합니다. Todo의 제목·설명·태그가 Schedule에 반영되고, 시간과 `deadline`은 서로 따라 움직입니다.
- `schedule_id`와 `deadline`은 함께 보낼 수 없습니다. 수정에서는 `deadline: null`도 마찬가지이고 둘 다 `422`입니다.
- `schedule_id: null`은 `422`입니다. 연결 해제는 `deadline: null`과 `linked_schedule_policy`로 합니다.

| 상황 | 응답 |
|------|------|
| Schedule이 없거나 내 것이 아님 (공유받은 Schedule 포함) | `404` `ScheduleNotFoundError` |
| 반복 일정 | `422` `RecurringScheduleCannotLinkTodoError` |
| 다른 Todo와 연결된 Schedule | `400` `ScheduleAlreadyLinkedToTodoError` |
| 이 Todo에 다른 Schedule이 연결돼 있는데 `linked_schedule_policy`가 없음 | `422` `LinkedSchedulePolicyRequiredError` |
| 이 Todo에 이미 연결된 Schedule | `200`, 바뀌는 것 없음 |

오류이면 Todo와 Schedule 모두 바뀌지 않습니다.

이 Todo에 다른 Schedule이 연결돼 있으면 `linked_schedule_policy`로 그 Schedule을 처리합니다. 값은 마감 제거 때와 같습니다(`delete`는 삭제, `unlink`는 일반 일정으로 유지). 연결된 Schedule이 없으면 정책은 무시됩니다.

```json
{ "schedule_id": "880e8400-e29b-41d4-a716-446655440003", "linked_schedule_policy": "unlink" }
```

!!! warning "주의"
    **tag_ids 변경 시 동작:**
    - Todo의 태그 업데이트
    - 연결된 Schedule의 태그도 함께 동기화

!!! note "status와 연결 타이머"
    status가 바뀌면(마감 설정·제거로 자동으로 바뀌는 경우 포함) 이 Todo의 RUNNING·PAUSED 타이머에 반영됩니다.
    `DONE`이면 완료, `CANCELLED`면 취소되고, `UNSCHEDULED`·`SCHEDULED`면 타이머는 그대로입니다.
    반대로 연결 타이머를 완료·취소하면 Todo가 `DONE`·`CANCELLED`가 됩니다 (이미 `DONE`·`CANCELLED`면 그대로).
    자세한 내용은 [타이머 가이드](timer.md)의 "연결 Todo와 상태 연동"을 참고하세요.

#### 다른 해야 할 일 목록으로 옮기기

```http
PATCH /v1/todos/{todo_id}
Content-Type: application/json

{ "todo_group_id": "990e8400-e29b-41d4-a716-446655440004" }
```

- 옮길 목록이 없거나 내 해야 할 일 목록이 아니면 `404`이고, 아무것도 바뀌지 않습니다.
- 하위 Todo(자식, 손자 …)도 모두 같은 목록으로 옮겨지며, 트리 모양은 그대로입니다.
- 부모가 옛 목록에 남으면 옮긴 Todo는 새 목록의 최상위(`parent_id: null`)가 됩니다.
- `parent_id`를 함께 보내면 새 목록을 기준으로 검사합니다. 지정한 부모가 새 목록에 없으면 `400`입니다.
- `todo_group_id: null`은 무시됩니다. Todo는 항상 해야 할 일 목록에 속합니다.

#### Todo 삭제

```http
DELETE /v1/todos/{todo_id}?linked_schedule_policy=delete&linked_timer_policy=unlink
```

!!! danger "`linked_schedule_policy` query param (#61)"
    **연결 Schedule이 있는 경우** 처리 방식을 반드시 지정해야 합니다. **서버 기본값은
    없으며**, 연결이 있는데 누락하면 `422`를 반환합니다. 연결이 없으면 생략할 수 있습니다.

    | 값 | 동작 |
    |----|------|
    | `delete` | 연결 Schedule 삭제 (접근권한 설정도 함께 정리) |
    | `unlink` | 연결만 해제 — Schedule은 일반 일정으로 유지 |

!!! danger "`linked_timer_policy` query param"
    **연결 타이머(`todo_id`가 이 Todo인 타이머)가 있는 경우** 처리 방식을 반드시 지정해야
    합니다. **서버 기본값은 없으며**, 연결이 있는데 누락하면 `422`를 반환합니다.
    연결이 없으면 생략할 수 있습니다.

    | 값 | 동작 |
    |----|------|
    | `delete` | 타이머 삭제 (접근권한 설정도 함께 정리) — `timer.deleted` 이벤트 |
    | `unlink` | 연결만 해제 (`todo_id` → NULL) — 독립 타이머로 유지, 실행 중이면 계속 실행. `timer.updated`(`action: update`) 이벤트 |

    `linked_schedule_policy=delete`로 함께 삭제되는 투영 일정에 걸린 타이머는 묻지 않고
    `schedule_id`만 해제됩니다. 이 Todo에도 연결된 타이머는 `linked_timer_policy`만 따릅니다.

!!! warning "주의"
    **삭제 동작:**
    - 연결 Schedule은 `linked_schedule_policy`에 따라 처리됩니다.
    - 연결 타이머는 `linked_timer_policy`에 따라 처리됩니다.
    - **자식 Todo는 삭제되지 않고 루트로 승격됩니다** (parent_id가 NULL로 변경)
    - 자식 Todo에 연결된 Schedule은 그대로 유지됩니다.

#### Todo 통계 조회

```http
GET /v1/todos/stats
GET /v1/todos/stats?todo_group_id=uuid
```

`todo_group_id`를 주면 그 해야 할 일 목록의 Todo만 셉니다. `by_tag`는 태그 그룹과 관계없이 Todo에 붙은 모든 태그를 셉니다.

**응답:**

```json
{
  "todo_group_id": "990e8400-e29b-41d4-a716-446655440004",
  "total_count": 15,
  "by_tag": [
    { "tag_id": "uuid1", "tag_name": "중요", "count": 5 },
    { "tag_id": "uuid2", "tag_name": "회의", "count": 3 }
  ]
}
```

---

### 해야 할 일 목록 API

해야 할 일 목록은 Todo를 담는 목록입니다. 사용자마다 기본 목록(`is_default: true`, 이름 `기본`, 색 `#2196F3`)이 하나 있고,
`todo_group_id` 없이 만든 Todo는 기본 목록에 들어갑니다. 기본 목록은 처음 필요할 때 서버가 만듭니다.

#### 목록 생성

```http
POST /v1/todos/groups
Content-Type: application/json

{
  "name": "업무",
  "color": "#FF5733",
  "description": "업무 관련 할 일"
}
```

**응답 (201 Created):**

```json
{
  "id": "990e8400-e29b-41d4-a716-446655440004",
  "name": "업무",
  "color": "#FF5733",
  "description": "업무 관련 할 일",
  "is_default": false,
  "created_at": "2024-01-15T09:00:00Z",
  "updated_at": "2024-01-15T09:00:00Z"
}
```

`is_default`는 읽기 전용입니다. 요청에 넣어도 무시되고, 새로 만든 목록은 항상 `false`입니다.

#### 목록 전체 조회

```http
GET /v1/todos/groups
```

기본 목록이 먼저 오고, 나머지는 이름순입니다. 기본 목록이 없으면 만든 뒤 응답 전에 커밋하므로,
받은 기본 목록 `id`로 곧바로 Todo를 만들 수 있습니다.

#### 목록 단건 조회

```http
GET /v1/todos/groups/{group_id}
```

#### 목록 수정

```http
PATCH /v1/todos/groups/{group_id}
Content-Type: application/json

{ "name": "회사", "color": "#3366FF" }
```

`name`, `color`, `description`을 바꿀 수 있습니다. 기본 목록도 바꿀 수 있습니다.

#### 목록 삭제

```http
DELETE /v1/todos/groups/{group_id}
```

- 목록의 Todo는 삭제되지 않고 **기본 목록으로 옮겨집니다**. 부모-자식 관계(트리 모양)는 그대로입니다.
- 기본 목록은 삭제할 수 없습니다 (`409`).

단건 조회·수정·삭제는 목록이 없거나 내 해야 할 일 목록이 아니면 `404`입니다.

!!! note "DB 레벨 보장"
    - 사용자당 기본 목록은 하나입니다. 부분 unique 인덱스 `uq_todo_group_owner_default`가 보장합니다.
    - `todo.todo_group_id` FK(`fk_todo_todo_group_id`)에는 `ondelete=RESTRICT`가 걸려 있습니다. 서비스 로직을 우회해
      Todo가 남아 있는 목록을 DB에서 직접 삭제하려 하면 무결성 오류로 거부됩니다.
      정상 API 경로에서는 Todo를 기본 목록으로 먼저 옮기므로 발화하지 않습니다.

---

### 태그 그룹 API

태그 그룹은 태그를 묶는 그룹입니다. Todo는 태그 그룹이 아니라 해야 할 일 목록에 속합니다.

#### 그룹 생성

```http
POST /v1/tags/groups
Content-Type: application/json

{
  "name": "업무",
  "color": "#FF5733",
  "description": "업무 관련 항목"
}
```

#### 그룹 목록 조회 (태그 포함)

```http
GET /v1/tags/groups
```

#### 그룹 수정

```http
PATCH /v1/tags/groups/{group_id}
```

#### 그룹 삭제

```http
DELETE /v1/tags/groups/{group_id}
```

!!! warning "주의 — 그룹 삭제는 그룹의 태그를 모두 삭제합니다"
    그룹에 속한 모든 Tag가 함께 삭제되고(CASCADE), Todo·Schedule·타이머에서 그 태그 연결도 사라집니다.
    Todo·Schedule·타이머 자체는 삭제되지 않습니다.

    복구할 수 없으므로 클라이언트는 삭제 전 확인 절차를 거치는 것을 권장합니다.

---

### Tag API

#### 태그 생성

```http
POST /v1/tags
Content-Type: application/json

{
  "name": "중요",
  "color": "#FF0000",
  "group_id": "550e8400-e29b-41d4-a716-446655440000"
}
```

#### 태그 목록 조회

```http
GET /v1/tags
```

#### 태그 수정

```http
PATCH /v1/tags/{tag_id}
```

#### 태그 삭제

```http
DELETE /v1/tags/{tag_id}
```

---

## GraphQL API

### Endpoint

```
POST /v1/graphql
```

개발 환경에서는 Apollo Sandbox UI를 통해 쿼리 테스트 가능합니다.

### Calendar 쿼리

캘린더 뷰에 필요한 일정 데이터를 조회합니다.

```graphql
query GetCalendar($startDate: Date!, $endDate: Date!, $tagFilter: TagFilterInput) {
  calendar(startDate: $startDate, endDate: $endDate, tagFilter: $tagFilter) {
    days {
      date
      events {
        id
        title
        description
        startAt
        endAt
        createdAt
        isRecurring
        parentId
        instanceStart
        tags {
          id
          name
          color
          groupId
        }
      }
    }
  }
}
```

**Variables:**

```json
{
  "startDate": "2024-01-01",
  "endDate": "2024-01-31",
  "tagFilter": {
    "tagIds": ["660e8400-e29b-41d4-a716-446655440001"],
    "groupIds": null
  }
}
```

### 태그 필터링 규칙

| 필터 | 방식 | 설명 |
|------|------|------|
| `tagIds` | AND | 지정된 태그를 **모두** 포함한 일정만 반환 |
| `groupIds` | OR | 해당 그룹의 태그 중 **하나라도** 있으면 반환 |

```graphql
# 태그 필터링 입력 타입
input TagFilterInput {
  tagIds: [UUID!]    # AND 방식
  groupIds: [UUID!]  # OR 방식 (그룹 내 태그)
}
```

### 응답 타입

```graphql
type Calendar {
  days: [Day!]!
}

type Day {
  date: Date!
  events: [Event!]!
}

type Event {
  id: UUID!
  title: String!
  description: String
  startAt: DateTime!
  endAt: DateTime!
  createdAt: DateTime!
  isRecurring: Boolean!
  parentId: UUID           # 반복 일정 원본 ID
  instanceStart: DateTime  # 가상 인스턴스 시작 시간 (수정/삭제용)
  tags: [TagType!]!
}

type TagType {
  id: UUID!
  name: String!
  color: String!
  description: String
  groupId: UUID!
  createdAt: DateTime!
  updatedAt: DateTime!
}
```

---

## 주요 기능

### 1. Todo-Schedule 자동 연동

Todo에 `deadline`을 설정하면 Schedule이 자동으로 생성됩니다.

```typescript
// deadline이 있는 Todo 생성
const response = await fetch('/v1/todos', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "프로젝트 마감",
    todo_group_id: groupId,
    tag_ids: [urgentTagId],
    deadline: "2024-01-20T18:00:00Z"  // deadline 설정
  })
});

const todo = await response.json();

// ✅ todo.schedules에 자동 생성된 Schedule 포함
console.log(todo.schedules[0]);
// {
//   id: "...",
//   title: "프로젝트 마감",
//   start_time: "2024-01-20T18:00:00Z",
//   end_time: "2024-01-20T19:00:00Z",  // deadline + 1시간
//   source_todo_id: todo.id,
//   tags: [{ name: "긴급", ... }]  // Todo의 태그가 복사됨
// }
```

### 2. 태그 동기화

Todo의 태그를 수정하면 연결된 Schedule의 태그도 자동으로 동기화됩니다.

```typescript
// Todo 태그 수정
await fetch(`/v1/todos/${todoId}`, {
  method: 'PATCH',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    tag_ids: [newTag1, newTag2]  // 태그 변경
  })
});

// ✅ 연결된 Schedule의 태그도 자동으로 동기화됨
```

### 3. 트리 구조 Todo

Todo는 부모-자식 관계를 통해 트리 구조로 구성할 수 있습니다.

```typescript
// 부모 Todo 생성
const parentTodo = await createTodo({
  title: "프로젝트",
  todo_group_id: groupId
});

// 자식 Todo 생성
const childTodo = await createTodo({
  title: "1단계: 설계",
  todo_group_id: groupId,   // 부모와 같은 해야 할 일 목록이어야 함
  parent_id: parentTodo.id  // 부모 지정
});
```

### 4. Schedule에서 Todo 생성

기존 Schedule에서 연관된 Todo를 생성할 수 있습니다. 두 가지 방법을 지원합니다.

#### 방법 1: Schedule 생성 시 Todo도 함께 생성

```typescript
// Schedule 생성 시 create_todo_options 옵션 사용
const response = await fetch('/v1/schedules', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "회의 준비",
    start_time: "2024-01-20T10:00:00Z",
    end_time: "2024-01-20T12:00:00Z",
    tag_ids: [tagId],
    create_todo_options: {
      todo_group_id: groupId  // Todo가 속할 해야 할 일 목록 (선택, 없으면 기본 목록)
    }
  })
});

const schedule = await response.json();
// ✅ schedule.source_todo_id에 자동 생성된 Todo ID 포함
```

#### 방법 2: 기존 Schedule에서 Todo 생성 (수동 API)

```typescript
// 기존 Schedule에서 Todo 생성 (todo_group_id는 선택, 없으면 기본 목록)
const response = await fetch(`/v1/schedules/${scheduleId}/todo?todo_group_id=${groupId}`, {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' }
});

const todo = await response.json();
// ✅ Todo 생성됨
// - title, description: Schedule에서 복사
// - deadline: Schedule의 start_time
// - tags: Schedule의 태그가 복사됨
// - status: SCHEDULED
```

!!! warning "주의"
    **제약사항**: 이미 Todo와 연결된 Schedule에서는 다시 Todo를 생성할 수 없습니다 (400 에러).

    두 방법 모두 `todo_group_id`가 내 해야 할 일 목록이 아니면 `404`입니다. 방법 1에서는 이때 Schedule도 생성되지 않습니다.

### 5. 캘린더 태그 필터링

GraphQL Calendar 쿼리에서 태그로 일정을 필터링할 수 있습니다.

```typescript
// 특정 태그가 있는 일정만 조회
const query = `
  query GetFilteredCalendar($startDate: Date!, $endDate: Date!, $tagFilter: TagFilterInput) {
    calendar(startDate: $startDate, endDate: $endDate, tagFilter: $tagFilter) {
      days {
        date
        events { id title tags { name } }
      }
    }
  }
`;

const variables = {
  startDate: "2024-01-01",
  endDate: "2024-01-31",
  tagFilter: {
    tagIds: [urgentTagId]  // "긴급" 태그가 있는 일정만
  }
};
```

---

## TypeScript 타입 정의

```typescript
// ============================================================
// Enums
// ============================================================

export type TodoStatus = "UNSCHEDULED" | "SCHEDULED" | "DONE" | "CANCELLED";
export type ScheduleState = "PLANNED" | "IN_PROGRESS" | "COMPLETED";

// ============================================================
// Tag & TagGroup
// ============================================================

export interface Tag {
  id: string;
  name: string;
  color: string;
  description?: string;
  group_id: string;
  created_at: string;
  updated_at: string;
}

export interface TagGroup {
  id: string;
  name: string;
  color: string;
  description?: string;
  goal_ratios?: Record<string, number>;
  created_at: string;
  updated_at: string;
  tags: Tag[];
}

export interface TagGroupCreate {
  name: string;
  color: string;
  description?: string;
}

export interface TagCreate {
  name: string;
  color: string;
  description?: string;
  group_id: string;
}

// ============================================================
// Schedule
// ============================================================

export interface Schedule {
  id: string;
  title: string;
  description?: string;
  start_time: string;
  end_time: string;
  recurrence_rule?: string;
  recurrence_end?: string;
  parent_id?: string;
  source_todo_id?: string;
  state: ScheduleState;
  created_at: string;
  tags: Tag[];
}

// ============================================================
// TodoGroup
// ============================================================

export interface TodoGroup {
  id: string;
  name: string;
  color: string;
  description?: string;
  is_default: boolean;  // 읽기 전용
  created_at: string;
  updated_at: string;
}

export interface TodoGroupCreate {
  name: string;
  color: string;
  description?: string;
}

// ============================================================
// Todo
// ============================================================

export interface Todo {
  id: string;
  title: string;
  description?: string;
  deadline?: string;
  todo_group_id: string;
  parent_id?: string;
  status: TodoStatus;
  created_at: string;
  tags: Tag[];
  schedules: Schedule[];
}

export interface TodoCreate {
  title: string;
  description?: string;
  todo_group_id?: string; // 없으면 기본 목록
  tag_ids?: string[];
  deadline?: string;
  schedule_id?: string; // 기존 Schedule 연결. deadline과 함께 보낼 수 없음
  parent_id?: string;
  status?: TodoStatus;
}

export interface TodoUpdate {
  title?: string;
  description?: string;
  todo_group_id?: string; // 바꾸면 하위 Todo도 함께 옮겨짐
  tag_ids?: string[];
  deadline?: string;
  schedule_id?: string; // 기존 Schedule 연결. deadline과 함께 보낼 수 없고 null 불가
  parent_id?: string;
  status?: TodoStatus;
}

// ============================================================
// API Response Types
// ============================================================

export interface TodoStats {
  todo_group_id?: string;
  total_count: number;
  by_tag: TagStat[];
}

export interface TagStat {
  tag_id: string;
  tag_name: string;
  count: number;
}

// ============================================================
// GraphQL Types
// ============================================================

export interface GqlEvent {
  id: string;
  title: string;
  description?: string;
  startAt: string;
  endAt: string;
  createdAt: string;
  isRecurring: boolean;
  parentId?: string;
  instanceStart?: string;
  tags: GqlTag[];
}

export interface GqlTag {
  id: string;
  name: string;
  color: string;
  description?: string;
  groupId: string;
  createdAt: string;
  updatedAt: string;
}

export interface GqlDay {
  date: string;
  events: GqlEvent[];
}

export interface GqlCalendar {
  days: GqlDay[];
}

export interface TagFilterInput {
  tagIds?: string[];
  groupIds?: string[];
}
```

---

## 사용 예시

### 전체 워크플로우 예시

```typescript
// 1. 태그 그룹 생성
const tagGroupResponse = await fetch('/v1/tags/groups', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    name: "업무",
    color: "#4A90D9"
  })
});
const tagGroup = await tagGroupResponse.json();

// 2. 태그 생성
const tagResponse = await fetch('/v1/tags', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    name: "긴급",
    color: "#FF4444",
    group_id: tagGroup.id
  })
});
const tag = await tagResponse.json();

// 3. 해야 할 일 목록 생성 (선택 — 건너뛰면 Todo는 기본 목록에 들어감)
const todoGroupResponse = await fetch('/v1/todos/groups', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    name: "업무",
    color: "#4A90D9"
  })
});
const todoGroup = await todoGroupResponse.json();

// 4. Todo 생성 (deadline 포함 → Schedule 자동 생성)
const todoResponse = await fetch('/v1/todos', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "프로젝트 마감",
    description: "최종 보고서 제출",
    todo_group_id: todoGroup.id,
    tag_ids: [tag.id],
    deadline: "2024-01-20T18:00:00Z"
  })
});
const todo = await todoResponse.json();

console.log("생성된 Todo:", todo);
console.log("자동 생성된 Schedule:", todo.schedules[0]);

// 5. 캘린더에서 조회 (GraphQL)
const calendarQuery = `
  query {
    calendar(startDate: "2024-01-01", endDate: "2024-01-31") {
      days {
        date
        events {
          id
          title
          startAt
          tags { name color }
        }
      }
    }
  }
`;

const calendarResponse = await fetch('/v1/graphql', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ query: calendarQuery })
});
const calendarData = await calendarResponse.json();

// 6. 태그로 필터링된 캘린더 조회
const filteredQuery = `
  query GetFiltered($tagFilter: TagFilterInput) {
    calendar(startDate: "2024-01-01", endDate: "2024-01-31", tagFilter: $tagFilter) {
      days {
        date
        events { id title }
      }
    }
  }
`;

const filteredResponse = await fetch('/v1/graphql', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    query: filteredQuery,
    variables: {
      tagFilter: { tagIds: [tag.id] }
    }
  })
});
```

### React Hook 예시

```typescript
import { useState, useEffect } from 'react';

// Todo 목록 조회 훅
function useTodos(todoGroupId?: string) {
  const [todos, setTodos] = useState<Todo[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  useEffect(() => {
    const fetchTodos = async () => {
      try {
        const params = todoGroupId ? `?todo_group_ids=${todoGroupId}` : '';
        const response = await fetch(`/v1/todos${params}`);
        if (!response.ok) throw new Error('Failed to fetch todos');
        const data = await response.json();
        setTodos(data);
      } catch (err) {
        setError(err as Error);
      } finally {
        setLoading(false);
      }
    };

    fetchTodos();
  }, [todoGroupId]);

  return { todos, loading, error };
}

// Todo 생성 훅
function useCreateTodo() {
  const [loading, setLoading] = useState(false);

  const createTodo = async (data: TodoCreate): Promise<Todo> => {
    setLoading(true);
    try {
      const response = await fetch('/v1/todos', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
      });
      
      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || 'Failed to create todo');
      }
      
      return await response.json();
    } finally {
      setLoading(false);
    }
  };

  return { createTodo, loading };
}

// 사용 예시
function TodoList() {
  const { todos, loading } = useTodos();
  const { createTodo } = useCreateTodo();

  const handleCreate = async () => {
    const newTodo = await createTodo({
      title: "새 할 일",
      todo_group_id: "todo-group-uuid",
      deadline: new Date().toISOString()
    });
    console.log("생성됨:", newTodo);
  };

  if (loading) return <div>로딩 중...</div>;

  return (
    <div>
      <button onClick={handleCreate}>Todo 추가</button>
      {todos.map(todo => (
        <div key={todo.id}>
          <h3>{todo.title}</h3>
          <p>상태: {todo.status}</p>
          <p>태그: {todo.tags.map(t => t.name).join(', ')}</p>
          {todo.deadline && <p>마감: {todo.deadline}</p>}
        </div>
      ))}
    </div>
  );
}
```

---

## 프론트엔드 마이그레이션 가이드

이벤트 기반 동기화·정책 도입에 따른 브레이킹 변경과 대응 방법입니다.

### 1. 마감 취소 — 연결 일정이 있으면 정책 명시

```json
// 이전
{ "deadline": null }
// 이후 (연결 일정이 있는 경우 — 없으면 이전 그대로 동작)
{ "deadline": null, "linked_schedule_policy": "delete" }
```

연결이 있는데 누락하면 `422`. UI 권장: *"연결된 일정도 삭제할까요, 일반 일정으로 남길까요?"* 선택 다이얼로그.

### 2. Todo 삭제 — 동일 정책을 query param으로

```http
DELETE /v1/todos/{id}?linked_schedule_policy=delete   // 또는 unlink
```

연결 일정이 있는 경우 필수, 없으면 생략 가능.

연결 타이머가 있으면 `linked_timer_policy=delete|unlink`도 필수입니다 (없으면 생략 가능, 누락 시 `422`).
UI 권장: *"연결된 타이머도 삭제할까요, 독립 타이머로 남길까요?"*

### 3. 연결 일정 직접 삭제 — `source_todo_policy`

```http
DELETE /v1/schedules/{id}?source_todo_policy=keep_deadline   // 또는 clear_deadline
```

응답의 `source_todo_id`가 있는 일정(마감 투영)에 필수. 일반 일정은 기존 그대로.
연결 타이머가 있으면 `linked_timer_policy`도 필수입니다 ([일정 가이드](schedule.md)).

### 4. 연결 일정의 반복 전환 — 정책과 함께만 가능

```json
// PATCH /v1/schedules/{id} — source-linked 일정에 recurrence_rule을 설정하는 경우
{ "recurrence_rule": "FREQ=WEEKLY;BYDAY=MO", "source_todo_policy": "keep_deadline" }
```

마감 투영은 반복이 될 수 없으므로, 전환 시 **자동으로 연결이 해제**됩니다. 정책 누락 → `422`.

### 5. `status`는 연동 유무 플래그

- `UNSCHEDULED`/`SCHEDULED`를 직접 보내는 코드는 제거를 권장합니다 (서버가 자동 계산).
- 보내는 경우 실제 연동 상태와 일치해야 하며, 불일치하면 `422`.
- 재오픈(DONE 해제): 연동이 있으면 `"SCHEDULED"`, 없으면 `"UNSCHEDULED"`를 전송.

### 6. `source_todo_id`는 쓰기 불가

`POST/PATCH /v1/schedules` payload에서 제거하세요 — 전송 시 `422`입니다
(이전 버전은 조용히 무시해서 연결됐다고 착각하기 쉬웠습니다). 연결 생성은 전용 흐름만:
deadline 설정, Todo의 `schedule_id`, `create_todo_options`, `POST /v1/schedules/{id}/todo`.

### 7. 항상 서버 응답으로 화면 갱신

변경 응답에는 최신 전체 상태(태그·연결·플래그)가 포함됩니다. 로컬 병합 대신 응답 기준으로 갱신하세요.

---

## 주의사항

### 1. 해야 할 일 목록을 정하지 않으면 기본 목록

`todo_group_id`를 빼면 Todo는 기본 해야 할 일 목록에 들어갑니다. 지정하면 내 해야 할 일 목록이어야 합니다 (아니면 `404`).

```typescript
// 기본 목록에 생성
await fetch('/v1/todos', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ title: "할 일" })
});

// 지정한 해야 할 일 목록에 생성
await fetch('/v1/todos', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "할 일",
    todo_group_id: todoGroupId
  })
});
```

자식 Todo는 부모와 같은 해야 할 일 목록이어야 합니다. 부모가 기본 목록이 아닌 목록에 있으면 자식을 만들 때도
같은 `todo_group_id`를 보내세요. 빼면 기본 목록으로 정해져 `400`입니다.

### 2. deadline 설정 시 Schedule 자동 생성

- Schedule의 `start_time`은 Todo의 `deadline`과 동일
- Schedule의 `end_time`은 `deadline + 1시간`으로 자동 설정
- Todo의 태그가 Schedule에 자동으로 복사됨
- 이미 있는 Schedule을 쓰려면 `deadline` 대신 `schedule_id`를 보냄 ([기존 Schedule 연결](#기존-schedule-연결))

### 3. 태그 동기화

Todo의 태그를 수정하면 연결된 모든 Schedule의 태그가 Todo의 태그로 **전체 교체(full-replace)** 됩니다.

!!! warning "계약: 연결된 일정의 태그는 할일 태그의 투영"
    연결된 Schedule에 개별적으로 붙인 태그는 Todo 태그 변경 시 **보존되지 않고 함께 교체**됩니다.
    일정에만 별도 태그를 유지하려면 Todo와 연결되지 않은 일정을 사용하세요.
    클라이언트는 변경 응답에 포함된 최신 태그 상태를 기준으로 화면을 갱신해야 하며,
    로컬에서 태그 목록을 병합·유지하지 않아야 합니다.

### 4. 삭제 시 동작

- **Todo 삭제**:
  - 연결된 Schedule은 `linked_schedule_policy`에 따라 처리 (delete: 삭제 / unlink: 일반 일정으로 보존)
  - 연결된 타이머는 `linked_timer_policy`에 따라 처리 (delete: 삭제 / unlink: 독립 타이머로 보존)
  - 자식 Todo는 삭제되지 않고 루트로 승격 (parent_id → NULL)
  - 자식 Todo에 연결된 Schedule은 유지됨
- **연결 Schedule을 직접 삭제**(`DELETE /v1/schedules/{id}`):
  - `source_todo_policy` 필수 (clear_deadline: 마감도 제거 / keep_deadline: 마감 유지)
  - 어느 쪽이든 Todo는 유지되고 연동 플래그만 `UNSCHEDULED`로 해제
  - 연결 타이머가 있으면 `linked_timer_policy` 필수
- **해야 할 일 목록 삭제**(`DELETE /v1/todos/groups/{id}`):
  - 목록의 Todo는 삭제되지 않고 기본 목록으로 이동 (부모-자식 관계 유지)
  - 기본 목록은 삭제 불가 (`409`)
  - DB 레벨로는 `todo.todo_group_id`에 `ondelete=RESTRICT` 안전핀이 있어 서비스 우회 삭제를 차단
- **태그 그룹 삭제**(`DELETE /v1/tags/groups/{id}`):
  - 그룹 내 모든 Tag 삭제 (CASCADE) — Todo·Schedule·타이머에서 그 태그 연결도 사라짐
  - Todo·Schedule·타이머는 유지됨

### 5. 날짜/시간 형식

모든 datetime 필드는 **ISO 8601** 형식을 사용합니다.

```typescript
// ✅ 올바른 형식
"2024-01-20T10:00:00Z"      // UTC
"2024-01-20T19:00:00+09:00" // 타임존 포함

// GraphQL Date 필드 (날짜만)
"2024-01-20"
```

---

## API 요약

### Todo API

| Method | Endpoint | 설명 |
|--------|----------|------|
| POST | `/v1/todos` | Todo 생성 |
| GET | `/v1/todos` | Todo 목록 조회 |
| GET | `/v1/todos/{id}` | Todo 단건 조회 |
| PATCH | `/v1/todos/{id}` | Todo 수정 |
| DELETE | `/v1/todos/{id}` | Todo 삭제 |
| GET | `/v1/todos/stats` | Todo 통계 조회 |

### 해야 할 일 목록 API

| Method | Endpoint | 설명 |
|--------|----------|------|
| POST | `/v1/todos/groups` | 해야 할 일 목록 생성 |
| GET | `/v1/todos/groups` | 해야 할 일 목록 전체 조회 (기본 목록이 없으면 생성) |
| GET | `/v1/todos/groups/{id}` | 해야 할 일 목록 단건 조회 |
| PATCH | `/v1/todos/groups/{id}` | 해야 할 일 목록 수정 (기본 목록 포함) |
| DELETE | `/v1/todos/groups/{id}` | 해야 할 일 목록 삭제 (Todo는 기본 목록으로 이동, 기본 목록은 `409`) |

### Tag API

| Method | Endpoint | 설명 |
|--------|----------|------|
| POST | `/v1/tags/groups` | 태그 그룹 생성 |
| GET | `/v1/tags/groups` | 태그 그룹 목록 조회 (태그 포함) |
| PATCH | `/v1/tags/groups/{id}` | 태그 그룹 수정 |
| DELETE | `/v1/tags/groups/{id}` | 태그 그룹 삭제 (그룹의 태그도 삭제) |
| POST | `/v1/tags` | 태그 생성 |
| GET | `/v1/tags` | 태그 목록 조회 |
| PATCH | `/v1/tags/{id}` | 태그 수정 |
| DELETE | `/v1/tags/{id}` | 태그 삭제 |

### Schedule API (Todo 연동)

| Method | Endpoint | 설명 |
|--------|----------|------|
| POST | `/v1/schedules` | Schedule 생성 (`create_todo_options`로 Todo 동시 생성 가능) |
| POST | `/v1/schedules/{id}/todo` | 기존 Schedule에서 Todo 생성 (`todo_group_id` 선택, 없으면 기본 목록) |

### GraphQL API

| Query | 설명 |
|-------|------|
| `calendar(startDate, endDate, tagFilter)` | 캘린더 데이터 조회 |

---

이 가이드를 참고하여 프론트엔드에서 Todo와 관련 기능을 구현하세요!
