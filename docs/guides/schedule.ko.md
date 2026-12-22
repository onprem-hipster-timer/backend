# 일정 타입 구분 가이드 (프론트엔드 개발자용)

## 개요

이 백엔드 API는 **일반 일정**과 **반복 일정**을 구분하여 처리합니다. 
프론트엔드에서 일정을 올바르게 표시하고 수정/삭제하려면 이 구분 방법을 이해해야 합니다.

## 일정 타입 구분 방법

### 1. 일반 일정 (Regular Schedule)

일반 일정은 한 번만 발생하는 일정입니다.

**구분 조건:**
- `recurrence_rule`이 `null` 또는 `undefined`
- `parent_id`가 `null` 또는 `undefined`

**예시:**
```typescript
interface Schedule {
  id: string;
  title: string;
  description: string | null;
  start_time: string; // ISO 8601 형식
  end_time: string;   // ISO 8601 형식
  recurrence_rule: null;        // ✅ null이면 일반 일정
  recurrence_end: null;
  parent_id: null;              // ✅ null이면 일반 일정
  created_at: string;
  tags: Tag[];
}

// 일반 일정 예시
const regularSchedule: Schedule = {
  id: "123e4567-e89b-12d3-a456-426614174000",
  title: "회의",
  description: "프로젝트 회의",
  start_time: "2024-01-15T10:00:00",
  end_time: "2024-01-15T12:00:00",
  recurrence_rule: null,  // ✅ 일반 일정
  recurrence_end: null,
  parent_id: null,        // ✅ 일반 일정
  instance_start: null,
  created_at: "2024-01-01T00:00:00",
  tags: []
};
```

### 2. 반복 일정 (Recurring Schedule)

반복 일정은 주기적으로 반복되는 일정입니다. 두 가지 형태가 있습니다:

#### 2-1. 원본 반복 일정 (Parent Recurring Schedule)

반복 일정의 원본입니다. 이 일정은 DB에 저장되며, 조회 시 가상 인스턴스로 확장됩니다.

**구분 조건:**
- `recurrence_rule`이 `null`이 아님 (RRULE 형식 문자열)
- `parent_id`가 `null` 또는 `undefined`

**예시:**
```typescript
// 원본 반복 일정 예시
const parentRecurringSchedule: Schedule = {
  id: "223e4567-e89b-12d3-a456-426614174000",
  title: "주간 회의",
  description: "매주 월요일 회의",
  start_time: "2024-01-01T10:00:00",  // 첫 번째 인스턴스 시작 시간
  end_time: "2024-01-01T12:00:00",
  recurrence_rule: "FREQ=WEEKLY;BYDAY=MO",  // ✅ 반복 규칙 있음
  recurrence_end: "2024-01-29T23:59:59",   // 반복 종료일
  parent_id: null,                         // ✅ 원본이므로 null
  instance_start: null,
  created_at: "2024-01-01T00:00:00",
  tags: []
};
```

#### 2-2. 가상 인스턴스 (Virtual Instance)

반복 일정의 특정 날짜 인스턴스입니다. 날짜 범위 조회 시 자동으로 생성되어 반환됩니다.

**구분 조건:**
- `recurrence_rule`이 `null` 또는 `undefined` (가상 인스턴스는 반복 규칙 없음)
- `parent_id`가 `null`이 아님 (원본 일정의 ID)

`instance_start`는 회차의 원래 시작 시간입니다. 시간을 옮기지 않은 회차는 `start_time`과 같고,
시간을 옮긴 회차는 `start_time`이 옮긴 시간, `instance_start`는 규칙상 원래 시간입니다.
회차를 조회·수정·삭제할 때는 `start_time`이 아니라 이 값을 `instance_start` 쿼리 파라미터로 그대로 보냅니다.
응답의 다른 시간 필드와 같이 `timezone` 파라미터에 따라 변환되며, 변환된 값을 그대로 보내도 같은 회차를 가리킵니다.
일반 일정과 원본 반복 일정에서는 `null`입니다.

**예시:**
```typescript
// 가상 인스턴스 예시 (원본 반복 일정의 2024-01-08 인스턴스)
const virtualInstance: Schedule = {
  id: "323e4567-e89b-12d3-a456-426614174000",  // 응답마다 새로 만들어지는 ID (요청 간에 유지되지 않음)
  title: "주간 회의",
  description: "매주 월요일 회의",
  start_time: "2024-01-08T10:00:00",  // 이 인스턴스의 시작 시간
  end_time: "2024-01-08T12:00:00",
  recurrence_rule: null,              // ✅ 가상 인스턴스는 반복 규칙 없음
  recurrence_end: null,
  parent_id: "223e4567-e89b-12d3-a456-426614174000",  // ✅ 원본 일정 ID
  instance_start: "2024-01-08T10:00:00",  // 회차의 원래 시작 시간 (조회/수정/삭제에 사용)
  created_at: "2024-01-01T00:00:00",  // 원본 일정의 생성 시간
  tags: []
};
```

## TypeScript 헬퍼 함수

프론트엔드에서 일정 타입을 구분하는 헬퍼 함수 예시:

```typescript
interface Schedule {
  id: string;
  title: string;
  description: string | null;
  start_time: string;
  end_time: string;
  recurrence_rule: string | null;
  recurrence_end: string | null;
  parent_id: string | null;
  instance_start: string | null;  // 가상 인스턴스만: 회차의 원래 시작 시간
  created_at: string;
  tags: Tag[];
}

/**
 * 일반 일정인지 확인
 */
function isRegularSchedule(schedule: Schedule): boolean {
  return schedule.recurrence_rule === null && schedule.parent_id === null;
}

/**
 * 원본 반복 일정인지 확인
 */
function isParentRecurringSchedule(schedule: Schedule): boolean {
  return schedule.recurrence_rule !== null && schedule.parent_id === null;
}

/**
 * 가상 인스턴스인지 확인
 */
function isVirtualInstance(schedule: Schedule): boolean {
  return schedule.recurrence_rule === null && schedule.parent_id !== null;
}

/**
 * 반복 일정 관련 일정인지 확인 (원본 또는 가상 인스턴스)
 */
function isRecurringSchedule(schedule: Schedule): boolean {
  return schedule.recurrence_rule !== null || schedule.parent_id !== null;
}

// 사용 예시
const schedule: Schedule = /* API 응답 */;

if (isRegularSchedule(schedule)) {
  console.log("일반 일정입니다");
  // 일반 일정 수정/삭제 로직
} else if (isParentRecurringSchedule(schedule)) {
  console.log("원본 반복 일정입니다");
  // 원본 반복 일정 수정/삭제 로직 (모든 인스턴스에 영향)
} else if (isVirtualInstance(schedule)) {
  console.log("가상 인스턴스입니다");
  // 가상 인스턴스 수정/삭제 로직 (특정 인스턴스만 영향)
}
```

## API 사용 가이드

### 일정 조회

날짜 범위로 일정을 조회하면 반복 일정은 자동으로 가상 인스턴스로 확장되어 반환됩니다.

```typescript
// GET /v1/schedules?start_date=2024-01-01T00:00:00&end_date=2024-01-31T23:59:59
const response = await fetch(
  `/v1/schedules?start_date=2024-01-01T00:00:00&end_date=2024-01-31T23:59:59`
);
const schedules: Schedule[] = await response.json();

// 반환된 schedules 배열에는:
// - 일반 일정들
// - 반복 일정의 가상 인스턴스들 (각 날짜별로)
// 이 포함됩니다.
```

`scope=shared`/`scope=all`로 조회하면 공유된 타인의 반복 일정도 같은 방식으로 범위 안의 회차로 확장됩니다
(예외 반영, `parent_id` 설정, `is_shared: true`, `owner_id`는 소유자). 자세한 내용은 [Visibility 가이드](visibility.ko.md)의 공유 리소스 조회를 참고하세요.

#### 제목으로 찾기

`title`에 정규식을 주면 제목이 그 정규식에 맞는 일정만 나옵니다. 기간(`start_date`, `end_date`)은 그대로 필요합니다.

```
GET /v1/schedules?start_date=2024-01-01T00:00:00Z&end_date=2024-12-31T23:59:59Z&title=^보고
```

- 정규식은 PostgreSQL 문법입니다. 단어 경계는 `\y`입니다(`\b`는 백스페이스 문자).
- 제목의 어디든 맞으면 나옵니다. 처음부터 맞추려면 `^`를 붙입니다.
- 대소문자를 구분합니다. 맨 앞에 `(?i)`를 붙이면 구분하지 않습니다.
- 반복 일정의 회차는 그 회차의 제목으로 견줍니다. 한 회차만 제목을 바꿨으면 바꾼 제목으로 견줍니다.
- 내 일정과 공유된 일정(`scope=shared`, `scope=all`) 모두에 적용됩니다.
- `tag_ids`, `group_ids`와 함께 주면 둘 다 맞는 일정만 나옵니다.
- 1자부터 200자까지 받습니다. 해석할 수 없는 정규식이거나 검사가 1초를 넘으면 `422`입니다.

`GET /v1/schedules/{id}`(`instance_start` 포함)와 `/v1/schedules/{id}/timers`, `/v1/schedules/{id}/timers/active`는 일정이 없거나 접근할 수 없으면 같은 `404` `ScheduleNotFoundError`입니다. 수정·삭제는 소유자만 할 수 있고, 다른 사용자의 일정이면 공유 여부와 상관없이 같은 `404`입니다([공개 범위 가이드](./visibility.ko.md#접근-제어-규칙)).

#### 반복 일정의 특정 인스턴스 조회
```typescript
// GET /v1/schedules/{parent_id}?instance_start={instance_start_time}
// 수정/삭제와 같이 parent_id와 instance_start로 회차를 가리킨다
const response = await fetch(
  `/v1/schedules/${schedule.parent_id}?instance_start=${encodeURIComponent(schedule.instance_start)}`
);
const instance: Schedule = await response.json();
```

- 목록의 인스턴스와 같은 모양을 반환합니다: `parent_id`는 원본 ID, `instance_start`는 회차의 원래 시작 시간, `start_time`/`end_time`은 회차 시간, 수정된 회차는 예외 값, `recurrence_rule`은 `null`, `id`는 응답마다 새로 만들어집니다.
- `instance_start` 쿼리는 규칙상 회차의 원래 시작 시간이며 1분 허용 오차로 맞춥니다. 오프셋이 있으면 UTC로 바꿔 비교하고, 없으면 UTC로 봅니다. `timezone` 파라미터는 응답 시간대만 바꿉니다.
- 시간을 옮긴 회차는 `start_time`(옮긴 시간)으로는 찾을 수 없습니다(404). 응답의 `instance_start` 필드를 보내세요.
- 공유된 반복 일정도 일정 조회와 같은 접근 권한으로 조회할 수 있으며 `is_shared: true`로 반환됩니다.

| 상황 | 응답 |
|------|------|
| 규칙에 해당 회차가 있음 | 200 |
| 규칙에 해당 시간의 회차가 없음 (다른 요일·시각, 첫 회차 이전, `recurrence_end` 이후) | 404 |
| 삭제된 회차 | 404 |
| 반복 일정이 아닌 일정에 `instance_start` 지정 | 400 (`RecurringScheduleError`, 수정/삭제와 같음) |
| 일정이 없거나 접근할 수 없음 (반복 일정인지와 상관없이) | 404 (`instance_start` 없이 조회할 때와 같음) |

`instance_start` 없이 호출하면 원본 반복 일정을 반환합니다.

### 일정 수정

#### 일반 일정 수정
```typescript
// PATCH /v1/schedules/{schedule_id}
const response = await fetch(`/v1/schedules/${schedule.id}`, {
  method: 'PATCH',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "수정된 제목",
    start_time: "2024-01-15T11:00:00",
    end_time: "2024-01-15T13:00:00"
  })
});
```

#### 반복 일정 전체 수정
```typescript
// PATCH /v1/schedules/{parent_id}
// instance_start 없이 호출하면 원본 반복 일정 전체가 수정됩니다 (모든 인스턴스에 영향)
const response = await fetch(`/v1/schedules/${schedule.id}`, {
  method: 'PATCH',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({
    title: "수정된 제목",
    recurrence_rule: "FREQ=WEEKLY;BYDAY=TU",  // 반복 규칙 변경
    recurrence_end: "2024-12-31T23:59:59"      // 종료일 변경
  })
});
```

#### 반복 일정의 특정 인스턴스 수정
```typescript
// PATCH /v1/schedules/{parent_id}?instance_start={instance_start_time}
// 가상 인스턴스를 수정할 때는 parent_id와 응답의 instance_start 필드를 함께 전송
const response = await fetch(
  `/v1/schedules/${schedule.parent_id}?instance_start=${encodeURIComponent(schedule.instance_start)}`,
  {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      title: "이 인스턴스만 수정된 제목",
      start_time: "2024-01-08T11:00:00",
      end_time: "2024-01-08T13:00:00"
    })
  }
);
```

회차 하나에 따로 둘 수 있는 값은 `title`, `description`, `start_time`, `end_time`, `tag_ids`입니다.

`state`, `recurrence_rule`, `recurrence_end`는 반복 일정 전체의 값입니다. 회차 수정 요청에 넣으면 오류 없이 무시됩니다.

회차를 보다가 이 값을 바꾸려면 회차의 `parent_id`로 `instance_start` 없이 수정합니다([반복 일정 전체 수정](#반복-일정-전체-수정)). 모든 회차에 적용됩니다.

### 일정 삭제

#### 일반 일정 삭제
```typescript
// DELETE /v1/schedules/{schedule_id}
const response = await fetch(`/v1/schedules/${schedule.id}`, {
  method: 'DELETE'
});
```

#### 반복 일정 전체 삭제
```typescript
// DELETE /v1/schedules/{parent_id}
// instance_start 없이 호출하면 원본 반복 일정 전체가 삭제됩니다 (모든 인스턴스 포함)
const response = await fetch(`/v1/schedules/${schedule.id}`, {
  method: 'DELETE'
});
```

#### 반복 일정의 특정 인스턴스 삭제
```typescript
// DELETE /v1/schedules/{parent_id}?instance_start={instance_start_time}
// 가상 인스턴스를 삭제할 때는 parent_id와 응답의 instance_start 필드를 함께 전송
const response = await fetch(
  `/v1/schedules/${schedule.parent_id}?instance_start=${encodeURIComponent(schedule.instance_start)}`,
  {
    method: 'DELETE'
  }
);
```

!!! danger "연결 타이머가 있는 일정 삭제에는 `linked_timer_policy` 필수"
    `schedule_id`가 이 일정인 타이머가 있으면 처리 방식을 함께 보내야 합니다
    (**서버 기본값 없음**, 누락 시 `422`). 연결 타이머가 없으면 생략할 수 있습니다.

    - `DELETE /v1/schedules/{id}?linked_timer_policy=delete|unlink`

    | 값 | 동작 |
    |----|------|
    | `delete` | 타이머 삭제 (접근권한 설정도 함께 정리) — `timer.deleted` 이벤트 |
    | `unlink` | 일정 연결만 해제 (`schedule_id` → NULL, `todo_id`는 유지) — 실행 중이면 계속 실행. `timer.updated`(`action: update`) 이벤트 |

    반복 일정의 마지막 인스턴스를 지워 원본이 삭제될 때는 생략하면 `unlink`입니다.

## UI 표시 가이드

### 캘린더 뷰

```typescript
// 캘린더에 일정 표시 시
schedules.forEach(schedule => {
  if (isRegularSchedule(schedule)) {
    // 일반 일정: 단순히 표시
    displaySchedule(schedule);
  } else if (isVirtualInstance(schedule)) {
    // 가상 인스턴스: 반복 일정 아이콘과 함께 표시
    displayRecurringInstance(schedule);
  }
});
```

### 일정 상세 뷰

```typescript
// 일정 상세 정보 표시
function renderScheduleDetails(schedule: Schedule) {
  if (isRegularSchedule(schedule)) {
    return (
      <div>
        <h2>{schedule.title}</h2>
        <p>일반 일정</p>
        {/* 일반 일정 정보 */}
      </div>
    );
  } else if (isParentRecurringSchedule(schedule)) {
    return (
      <div>
        <h2>{schedule.title}</h2>
        <p>반복 일정 (원본)</p>
        <p>반복 규칙: {schedule.recurrence_rule}</p>
        {/* 원본 반복 일정 정보 */}
      </div>
    );
  } else if (isVirtualInstance(schedule)) {
    return (
      <div>
        <h2>{schedule.title}</h2>
        <p>반복 일정 (인스턴스)</p>
        <p>원본 ID: {schedule.parent_id}</p>
        {/* 가상 인스턴스 정보 */}
      </div>
    );
  }
}
```

## Todo 연동 (source-linked 일정)

`source_todo_id`가 있는 일정은 **Todo의 마감(deadline)을 캘린더에 투영**한 것입니다.
할일당 투영 일정은 정확히 1개이며(DB 제약), 연동 규칙은 다음과 같습니다.

| 필드 | 원본 | 동작 |
|------|------|------|
| 제목·설명·태그 | Todo | Todo 변경이 항상 투영에 반영 (태그는 전체 교체) |
| 시작 시간 | 양방향 | 일정 시간 이동 → Todo `deadline` 역반영, deadline 변경 → 시작 시간 이동 |
| 일정 길이 | Schedule | 사용자가 조정한 길이는 deadline 변경에도 보존 |

!!! danger "source-linked 일정의 삭제·반복 전환에는 `source_todo_policy` 필수"
    투영이 마감 표시이기를 그만두는 두 경우 모두 source Todo 처리를 클라이언트가
    명시합니다 (**서버 기본값 없음**, 누락 시 `422`):

    - `DELETE /v1/schedules/{id}?source_todo_policy=clear_deadline|keep_deadline`
    - 반복 전환: `PATCH` body에 `recurrence_rule`과 함께 `source_todo_policy` 전송 —
      마감은 시점이므로 반복 시리즈가 될 수 없어 **자동으로 연결이 해제**된 뒤 적용됩니다

    | 값 | 동작 |
    |----|------|
    | `clear_deadline` | Todo의 `deadline`도 제거 |
    | `keep_deadline` | `deadline` 유지 (연동 플래그만 `UNSCHEDULED`로 해제) |

!!! warning "`source_todo_id`는 쓰기 불가"
    `POST/PATCH /v1/schedules` payload에 `source_todo_id`를 실으면 `422`입니다.
    연결 생성은 전용 흐름만 사용하세요: Todo의 deadline 설정, 기존 일정에 Todo 연결(Todo의 `schedule_id`),
    `create_todo_options`, `POST /v1/schedules/{id}/todo`. (상세: [Todo 가이드](todo.md)의 프론트엔드 마이그레이션 가이드)

## 주의사항

1. **가상 인스턴스는 DB에 저장되지 않습니다**
   - 날짜 범위 조회 시에만 동적으로 생성됩니다
   - 각 가상 인스턴스의 `id`는 응답마다 새로 만들어지며 요청 간에 유지되지 않습니다. 이 `id`로는 조회·수정·삭제할 수 없습니다
   - 회차는 `parent_id`와 응답의 `instance_start` 필드(회차의 원래 시작 시간)로 가리킵니다. 시간을 옮긴 회차는 `start_time`과 값이 다릅니다

2. **가상 인스턴스 조회/수정/삭제 시**
   - `parent_id`와 `instance_start`를 함께 전송해야 합니다
   - 이렇게 하면 해당 인스턴스만 수정/삭제되고, 다른 인스턴스는 영향받지 않습니다
   - 공유된 일정의 인스턴스는 다른 공유 일정과 같이 수정/삭제할 수 없습니다 (404)

3. **원본 반복 일정 수정/삭제 시**
   - `instance_start` 쿼리 파라미터 없이 원본 일정 ID로 수정/삭제하면 모든 인스턴스에 영향을 줍니다
   - 반복 규칙(`recurrence_rule`), 종료일(`recurrence_end`), 제목, 설명 등을 수정하면 모든 인스턴스가 변경됩니다
   - 특정 인스턴스만 수정/삭제하려면 `instance_start` 쿼리 파라미터를 포함하여 가상 인스턴스 API를 사용하세요

4. **반복 규칙 형식**
   - `recurrence_rule`은 RRULE 형식을 따릅니다
   - 예: `"FREQ=WEEKLY;BYDAY=MO"` (매주 월요일)
   - 예: `"FREQ=DAILY;INTERVAL=2"` (2일마다)
   - 반복을 끝내려면 규칙에 `COUNT`나 `UNTIL`을 적거나 `recurrence_end`를 보냅니다. 둘 이상이면 먼저 닿는 쪽에서 끝납니다
   - `UNTIL`은 UTC로 적습니다. `"FREQ=WEEKLY;BYDAY=MO;UNTIL=20240129T100000Z"`는 2024-01-29 10:00(UTC)에 시작하는 회차까지 반복합니다
   - 시간대 없는 `UNTIL`(`20240129T100000`)도 UTC 시각으로 읽고, 날짜만 있는 `UNTIL`(`20240129`)은 그날 00:00(UTC)으로 읽습니다

## 요약

| 일정 타입 | `recurrence_rule` | `parent_id` | 설명 |
|---------|------------------|-------------|------|
| 일반 일정 | `null` | `null` | 한 번만 발생하는 일정 |
| 원본 반복 일정 | `"FREQ=..."` | `null` | 반복 일정의 원본 (DB에 저장) |
| 가상 인스턴스 | `null` | 원본 ID | 반복 일정의 특정 날짜 인스턴스 (조회 시 생성, `instance_start`로 가리킴) |

이 가이드를 참고하여 프론트엔드에서 일정을 올바르게 처리하세요!
