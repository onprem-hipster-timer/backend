# REST API 레퍼런스

전체 API 스펙을 Swagger UI 형식으로 확인할 수 있습니다.

<swagger-ui src="openapi.json"/>

## 주요 엔드포인트

### 일정 (Schedules)

```http
GET    /v1/schedules                    # 날짜 범위로 일정 조회
POST   /v1/schedules                    # 새 일정 생성
GET    /v1/schedules/{id}               # 특정 일정 조회
PATCH  /v1/schedules/{id}               # 일정 수정
DELETE /v1/schedules/{id}               # 일정 삭제
GET    /v1/schedules/{id}/timers        # 일정의 타이머 조회
GET    /v1/schedules/{id}/timers/active # 활성 타이머 조회
```

### 타이머 (Timers)

```http
GET    /v1/timers/{id}           # 타이머 조회
PATCH  /v1/timers/{id}           # 타이머 수정
DELETE /v1/timers/{id}           # 타이머 삭제
```

!!! warning "주의"
    **참고**: 타이머 생성 및 제어(생성, 일시정지, 재개, 중지)는 WebSocket API를 통해 처리됩니다.

### 투두 (Todos)

```http
GET    /v1/todos                 # 투두 목록 조회
POST   /v1/todos                 # 투두 생성
GET    /v1/todos/{id}            # 특정 투두 조회
PATCH  /v1/todos/{id}            # 투두 수정 (해야 할 일 목록 이동 포함)
DELETE /v1/todos/{id}            # 투두 삭제
GET    /v1/todos/stats           # 통계 조회
GET    /v1/todos/groups          # 해야 할 일 목록 전체 조회 (기본 목록이 없으면 생성)
POST   /v1/todos/groups          # 해야 할 일 목록 생성
GET    /v1/todos/groups/{id}     # 특정 해야 할 일 목록 조회
PATCH  /v1/todos/groups/{id}     # 해야 할 일 목록 수정
DELETE /v1/todos/groups/{id}     # 해야 할 일 목록 삭제 (투두는 기본 목록으로 이동)
```

### 태그 (Tags)

```http
GET    /v1/tags/groups           # 태그 그룹 목록 조회 (태그 포함)
POST   /v1/tags/groups           # 태그 그룹 생성
GET    /v1/tags/groups/{id}      # 특정 태그 그룹 조회
PATCH  /v1/tags/groups/{id}      # 태그 그룹 수정
DELETE /v1/tags/groups/{id}      # 태그 그룹 삭제 (그룹의 태그도 삭제)
GET    /v1/tags                  # 태그 목록 조회
POST   /v1/tags                  # 태그 생성
DELETE /v1/tags/{id}             # 태그 삭제
```

### 미팅 (Meetings)

```http
POST   /v1/meetings                                     # 미팅 생성
GET    /v1/meetings                                     # 내가 만든 미팅 목록
GET    /v1/meetings/{id}                                # 미팅 조회 (public이면 로그인 없이)
PATCH  /v1/meetings/{id}                                # 미팅 수정 (생성자)
DELETE /v1/meetings/{id}                                # 미팅 삭제 (생성자). 그 미팅의 게스트도 폐기
POST   /v1/meetings/{id}/participate                    # 참여 등록 (회원, 그 미팅의 게스트)
DELETE /v1/meetings/{id}/participants/{participant_id}  # 참여자 빼기 (생성자). 게스트 참여자는 그 게스트를 폐기
POST   /v1/meetings/{id}/guest-import                   # 게스트 가져오기 (회원). 본문의 게스트 JWT로 그 게스트의 가능 시간을 자기 참여자에 합치고 게스트를 폐기
PUT    /v1/meetings/{id}/availability                   # 자기 참여자의 가능 시간 설정
GET    /v1/meetings/{id}/availability                   # 참여자별 가능 시간
GET    /v1/meetings/{id}/result                         # 칸마다 가능한 인원 수 (public이면 로그인 없이)
```

자세한 내용은 [미팅 가이드](../guides/meeting.ko.md)를 봅니다.

### 접근권한 (Visibility)

```http
PUT    /v1/visibility/{resource_type}/{resource_id}   # 접근권한 설정/변경
GET    /v1/visibility/{resource_type}/{resource_id}   # 접근권한 조회
DELETE /v1/visibility/{resource_type}/{resource_id}   # 접근권한 삭제 (PRIVATE 복귀)
```

!!! info "`resource_type`"
    `schedule`, `timer`, `todo`, `meeting` 중 하나를 사용합니다.

!!! info "접근할 수 없는 리소스"
    일정·타이머·투두·미팅 경로는 접근할 수 없는 리소스에 그 리소스가 없을 때와 같은 `404`를 돌려줍니다. 접근권한 경로는 리소스가 없거나 소유자가 아니면 `404`입니다. 자세한 내용은 [공개 범위 가이드](../guides/visibility.ko.md#접근-제어-규칙)를 봅니다.

### 친구 (Friends)

```http
GET    /v1/friends                       # 친구 목록 (display_name·avatar_url 포함)
GET    /v1/friends/ids                    # 친구 ID 목록
GET    /v1/friends/check/{user_id}        # 친구 여부 확인
POST   /v1/friends/requests               # 친구 요청 (email 또는 friend_code)
GET    /v1/friends/requests/received      # 받은 요청 (requester_display_name 포함)
GET    /v1/friends/requests/sent          # 보낸 요청
POST   /v1/friends/requests/{id}/accept   # 요청 수락
POST   /v1/friends/requests/{id}/reject   # 요청 거절
DELETE /v1/friends/requests/{id}          # 보낸 요청 취소
DELETE /v1/friends/{id}                   # 친구 삭제
POST   /v1/friends/block/{user_id}        # 차단
DELETE /v1/friends/block/{user_id}        # 차단 해제
```

!!! info "친구 요청 (`POST /v1/friends/requests`)"
    바디는 `{ "email": "..." }` 또는 `{ "friend_code": "..." }` 중 **정확히 하나**를 보냅니다 — **이메일**(형식 검증, 저장된 검증 이메일과 매칭, 계정 열거 방지를 위해 항상 `202` 균일 응답) 또는 **친구코드**(무작위 공유 코드 직접 매칭, 미존재 시 `404`). 둘 다 보내거나 둘 다 비우거나 `null`을 보내면 `422`. 사용자 검색/디렉터리는 제공하지 않습니다. 친구코드는 `GET /v1/users/me`로 확인합니다.

### 사용자 (Users)

```http
GET    /v1/users/me                       # 본인 표시정보 + 친구코드(공유용)
PUT    /v1/users/me/consent               # 약관 동의 기록 (사용성 분석 동의는 선택)
PUT    /v1/users/me/consent-notice        # 다음 약관 예고 확인 기록
POST   /v1/users/me/deletion              # 회원 탈퇴 신청 (휴면)
DELETE /v1/users/me/deletion              # 회원 탈퇴 신청 취소
```

!!! info "약관 동의와 사용성 분석 동의"
    `PUT /v1/users/me/consent`의 본문은 `{"version": "<consent_version>", "age_over_14": true, "terms": true, "privacy": true, "analytics": true}`입니다. `version`은 `GET /v1/users/me`의 `consent_version`이고(다르면 `409`), 세 항목은 모두 `true`여야 합니다(아니면 `422`). `analytics`(사용성 분석 동의)는 선택이고 `true`, `false`, `null` 또는 생략입니다. 생략이나 `null`은 고르지 않은 것이고, 불리언이 아닌 값은 `422`입니다. 응답은 본인 프로필(`GET /v1/users/me`와 같은 모양, `200`)입니다.
    같은 버전에 다시 보내면 처음 동의 기록은 그대로 두고 `analytics`만 바꿉니다. 생략·`null`이거나 저장된 값과 같으면 바꾸지 않습니다. 동의 기록은 약관 버전마다 따로라, 약관 버전이 바뀌면 새 버전에 동의할 때 보낸 `analytics`부터 시작합니다.
    프로필 응답의 `analytics_consent`는 현재 약관 버전에 동의할 때 고른 값(`true`, `false`, 고르지 않았으면 `null`)이고 `analytics_consent_updated_at`은 그 값을 마지막으로 정한 시각입니다. 현재 버전에 동의하지 않았으면(`consent_required: true`) 둘 다 `null`입니다. `CONSENT_ENFORCED`면 동의하지 않은 회원도 이 경로를 부를 수 있고, 휴면 계정은 `423`입니다. 계정을 파기하면 동의 기록과 함께 지웁니다.

!!! info "다음 약관 예고"
    운영자가 다음 약관을 예고하면(`CONSENT_NEXT_*`, [설정](../getting-started/configuration.ko.md#약관-동의)) 프로필 응답의 `consent_notice`가 `{"version": "2027-01-01", "effective_at": "2026-12-31T15:00:00+0000", "url": "https://...", "requires_reconsent": true, "message": "...", "in_effect": false, "seen_at": null}`입니다. 예고가 없으면 `null`입니다. `effective_at`은 UTC이고, `in_effect`는 시행 시각이 지났으면 `true`입니다. `url`과 `message`는 설정하지 않았으면 `null`이고, `message`는 운영자가 쓴 그대로입니다. `seen_at`은 이 회원이 지금의 예고 내용을 처음 확인한 시각(UTC)이고, 확인하지 않았으면 `null`입니다.
    `requires_reconsent`가 `true`면 시행 시각부터 `consent_version`이 예고한 버전으로 바뀌어 다시 동의해야 합니다(`consent_required: true`). 그 전에는 예고한 버전으로 동의하면 `409`입니다. `false`면 `consent_version`은 바뀌지 않습니다.
    클라이언트는 `consent_notice`가 있고 `seen_at`이 `null`이면 예고를 눈에 띄게 보여 주고, 회원이 닫으면 `PUT /v1/users/me/consent-notice`에 `{"version": "<consent_notice.version>"}`을 보냅니다. `consent_notice`가 있는 동안에는 예고를 다시 열어 볼 자리를 조용히 둡니다. 확인은 기기와 상관없이 회원마다 한 번입니다.
    `PUT /v1/users/me/consent-notice`는 지금의 예고 내용을 처음 확인한 시각을 기록하고 `204`로 답하며, 다음 프로필 응답의 `seen_at`이 그 시각입니다. 다시 보내도 처음 시각을 둡니다. 운영자가 같은 버전의 시행 시각·주소·재동의 여부·안내 문구를 바꾸면 `seen_at`은 다시 `null`이 되고, 다시 확인하면 새 내용의 시각을 따로 기록합니다(이전 기록은 남습니다). 예고한 버전이 아니거나 예고가 없으면 `409`(`ConsentNoticeVersionMismatchError`)입니다. 동의가 필요한 회원도 부를 수 있고, 휴면 계정은 `423`입니다. 계정을 파기하면 동의 기록과 함께 지웁니다.

!!! info "회원 탈퇴"
    신청하면 계정이 휴면이 되고 모든 기기의 로그인 세션이 끊깁니다. 휴면 계정의 데이터는 다른 사용자에게 보이지 않고, 프로필 조회와 탈퇴 신청·취소 외의 인증 요청은 `423`(`message: "account_deletion_pending"`)입니다. 다시 로그인해 취소할 수 있으며, 응답의 `deletion_scheduled_at`(신청 + `ACCOUNT_DELETION_GRACE_DAYS`일)이 지나면 다음 파기 실행이 모든 데이터와 로그인 계정을 지웁니다. 파기한 계정의 토큰은 `401`(`message: "account_deleted"`)입니다.

### 게스트 (Guests)

`GUEST_ENABLED=true`일 때만 응답합니다(꺼져 있으면 404).

```http
POST   /v1/guests/lookup                  # 리소스에서 그 이름의 게스트 로그인 식별자(handle) 찾기 (인증 없음)
POST   /v1/guests                         # 게스트 생성 (인증 없음). handle 반환
DELETE /v1/guests/me                      # 게스트가 자기를 폐기 (게스트 JWT)
GET    /v1/guests/me/consent              # 게스트의 약관 동의 상태 (게스트 JWT). consent_version, consent_required, consent_notice
PUT    /v1/guests/me/consent              # 게스트의 약관 동의 기록 (게스트 JWT)
```

게스트는 `handle`과 비밀번호로 회원처럼 인증 서버에서 로그인하고 JWT를 받습니다. 이름 찾기·생성·자기 삭제에는 Turnstile 토큰(`X-Turnstile-Token` 헤더)이 필요하고, 토큰은 한 번만 쓸 수 있습니다. 약관 동의 조회·기록은 토큰을 받지 않습니다. 게스트는 회원처럼 계정을 만들고 로그인한 뒤 동의합니다. 동의 상태의 `consent_version`·`consent_required`·`consent_notice`는 회원 프로필의 같은 필드와 뜻이 같고(게스트의 `consent_notice.seen_at`은 항상 `null`), 동의 기록의 본문은 회원의 `PUT /v1/users/me/consent`와 같아 선택 항목 `analytics`도 같은 규칙으로 기록합니다. `CONSENT_ENFORCED`면 현재 약관 버전에 동의하지 않은 게스트(방금 만든 게스트 포함)는 동의 조회·기록과 자기 삭제 밖의 게스트 경로가 `428`(`message: "consent_required"`)입니다. 게스트 토큰은 위 경로와 게스트를 받는 리소스 경로(미팅의 조회·참여·가능 시간·결과, [미팅 가이드](../guides/meeting.ko.md#접근-권한)) 외의 모든 인증 경로에서 `403`입니다. 자세한 내용은 [게스트 가이드](../guides/guest.ko.md)를 봅니다.

### 푸시 (Push)

```http
GET    /v1/push/config                    # 푸시 사용 여부와 VAPID 공개 키
PUT    /v1/push/subscriptions             # 구독 등록 (endpoint가 같으면 바꿈)
DELETE /v1/push/subscriptions             # 구독 삭제
POST   /v1/push/test                      # 내 모든 구독으로 시험 알림 전송
```

!!! info "푸시 구독"
    `GET /v1/push/config`의 응답은 `{"enabled": true, "vapid_public_key": "..."}`입니다. 푸시 설정([설정](../getting-started/configuration.ko.md#web-push))이 없으면 `enabled`가 `false`, `vapid_public_key`가 `null`이고, 구독 등록과 시험 전송은 `404`입니다.
    `PUT /v1/push/subscriptions`의 본문은 `{"endpoint": "https://...", "keys": {"p256dh": "...", "auth": "..."}, "locale": "ko-KR", "timezone": "Asia/Seoul"}`이고 `204`로 답합니다. `endpoint`와 `keys`는 브라우저의 `PushSubscription.toJSON()` 값입니다. `endpoint`가 허용한 푸시 서버(`PUSH_ENDPOINT_ALLOWED_HOSTS`)의 https 주소가 아니면 `422`입니다. 앱을 열 때마다 다시 등록합니다. 같은 `endpoint`를 다시 등록하면 내용을 바꾸고 소유자를 현재 사용자로 둡니다. 사용자의 구독이 `PUSH_SUBSCRIPTION_LIMIT`를 넘으면 가장 오래 등록되지 않은 구독부터 지웁니다.
    `DELETE /v1/push/subscriptions`의 본문은 `{"endpoint": "https://..."}`이고 `204`로 답합니다. 로그아웃할 때 부릅니다. 그 `endpoint`의 내 구독이 없으면 `404`입니다.
    `POST /v1/push/test`의 응답은 `{"results": [{"outcome": "ok", "status": 201}]}`이고 구독마다 하나입니다. `outcome`은 `ok`(푸시 서버가 접수함), `gone`(구독이 없어져 지움), `retry`(일시 오류), `rejected`(푸시 서버가 거절했거나 보낼 수 없는 구독)입니다. `status`는 푸시 서버의 응답 상태이고, 응답을 받지 못했으면 `null`입니다. `rejected`가 3번 이상, 하루 넘게 이어진 구독은 지웁니다.
    친구 요청을 받거나 보낸 요청이 수락되면 등록한 모든 구독으로 알림이 갑니다. 받는 사람마다 한 시간에 `NOTIFICATION_INSTANT_HOURLY_LIMIT`개까지 보냅니다. 내 타이머의 시간이 끝나도 알림이 가고, 이 알림에는 상한이 없습니다.
    회원만 부를 수 있고 게스트 토큰은 `403`입니다. 계정을 파기하면 구독도 지웁니다.

### 공휴일 (Holidays)

```http
GET    /v1/holidays              # 공휴일 목록 조회
```

## 상세 가이드

각 API에 대한 상세한 사용법은 다음 가이드를 참조하세요:

- [일정 가이드](../guides/schedule.ko.md)
- [타이머 가이드](../guides/timer.ko.md)
- [투두 가이드](../guides/todo.ko.md)
- [친구 가이드](../guides/friend.ko.md)
- [공개 설정 가이드](../guides/visibility.ko.md)
- [미팅 가이드](../guides/meeting.ko.md)
