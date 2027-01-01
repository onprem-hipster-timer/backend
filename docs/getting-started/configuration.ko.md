# 구성

이 가이드는 Hipster Timer Backend에서 사용할 수 있는 모든 구성 옵션을 다룹니다.

## 환경 변수

구성은 `.env` 파일 또는 환경 변수를 통해 수행됩니다.

## 환경 모드

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `ENVIRONMENT` | 런타임 환경 (`development`, `staging`, `production`) | `development` |

!!! warning "주의"
    **프로덕션 모드**: `ENVIRONMENT=production`일 때 다음 설정이 자동 적용됩니다:
    - `DEBUG` → `False`
    - `OPENAPI_URL` → `""` (비활성화)
    - `DOCS_URL` → `""` (비활성화)
    - `REDOC_URL` → `""` (비활성화)
    - `GRAPHQL_ENABLE_PLAYGROUND` → `False`
    - `GRAPHQL_ENABLE_INTROSPECTION` → `False`

## 핵심 설정

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `DOCS_ENABLED` | 모든 API 문서 마스터 스위치 (Swagger, ReDoc, GraphQL Sandbox) | `True` |
| `DEBUG` | 디버그 모드 활성화 | `True` |
| `OPENAPI_URL` | OpenAPI 스키마 URL (빈 문자열로 비활성화) | `/openapi.json` |
| `DOCS_URL` | Swagger UI URL (빈 문자열로 비활성화) | `/docs` |
| `REDOC_URL` | ReDoc URL (빈 문자열로 비활성화) | `/redoc` |
| `LOG_LEVEL` | 로그 레벨 | `INFO` |
| `HOLIDAY_API_SERVICE_KEY` | 공공데이터포털 API 키 | - |
| `HOLIDAY_API_BASE_URL` | 공휴일(천문연구원 특일정보) API 베이스 URL | `https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService` |
| `GRAPHQL_ENABLE_PLAYGROUND` | GraphQL Sandbox 활성화 | `True` |
| `GRAPHQL_ENABLE_INTROSPECTION` | GraphQL Introspection 허용 | `True` |

!!! warning "이미 배포된 버전의 HTTPS 적용"
    `HOLIDAY_API_BASE_URL` 기본값은 `https://`이지만, **현재 배포 태그(`v2026.06.12-cfa3200`)까지의 빌드는 `http://`를 기본값으로 포함**합니다. 해당 버전을 운영 중이라면 API 키(`HOLIDAY_API_SERVICE_KEY`)와 응답이 평문으로 전송되는 것을 막기 위해, 빌드를 갱신하기 전까지 환경변수로 HTTPS 주소를 직접 주입하세요.

    ```bash
    HOLIDAY_API_BASE_URL=https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService
    ```

## 데이터베이스 구성

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `DATABASE_URL` | DB 연결 문자열 | `sqlite:///./schedule.db` |
| `POOL_SIZE` | 연결 풀 크기 | `5` |
| `MAX_OVERFLOW` | 최대 초과 연결 수 | `10` |
| `DB_POOL_PRE_PING` | 사용 전 연결 유효성 검사 | `True` |
| `DB_POOL_RECYCLE` | 연결 재활용 시간 (초) | `3600` |
| `DB_KEEPALIVE_INTERVAL_SECONDS` | 주기적 keep-alive `SELECT 1` 실행 간격 (초). `0` 이하면 비활성화 | `0` |

**데이터베이스 URL 예시:**

```bash
# SQLite (개발)
DATABASE_URL=sqlite:///./schedule.db

# PostgreSQL (프로덕션)
DATABASE_URL=postgresql://user:password@localhost:5432/dbname
```

PostgreSQL에서는 읽기만 하는 요청의 트랜잭션을 `READ ONLY`로 엽니다. 그 트랜잭션의 쓰기와 행 잠금은 PostgreSQL이 거절합니다. SQLite에는 이 구분이 없습니다.

!!! tip "DB Keep-Alive (유휴 자동 정지 방지)"
    일부 관리형/서버리스 데이터베이스는 일정 시간 트래픽이 없으면 인스턴스를
    자동으로 일시 정지시키거나 유휴 연결을 끊습니다. `DB_KEEPALIVE_INTERVAL_SECONDS`를
    양수(초)로 설정하면 해당 주기마다 가벼운 `SELECT 1` 쿼리를 실행해 DB를 깨운 상태로
    유지합니다. `0`(기본값) 또는 음수면 비활성화됩니다.

    초 변환표:

    | 주기 | 초 |
    |------|----|
    | 5분 | `300` |
    | 1시간 | `3600` |
    | 6시간 | `21600` |
    | 12시간 | `43200` |
    | 1일 | `86400` |
    | (참고) 7일 = Supabase 정지 기준 | `604800` |

    주기는 정지 기준(7일)보다 충분히 짧게 두세요. 앱 재시작·장애로 한 번 놓쳐도
    여유가 있도록 `86400`(1일) 정도를 권장합니다.

## 인증 (OIDC)

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `OIDC_ENABLED` | OIDC 인증 활성화 | `True` |
| `OIDC_ISSUER_URL` | 토큰의 `iss`와 글자 하나까지 같은 값. 인증 서버의 공개 주소 뒤에 `/`를 붙인다 (예: `https://auth.example.com/`) | - |
| `OIDC_AUDIENCE` | 토큰의 `aud`에 있어야 하는 값. 앱 클라이언트를 등록할 때 정한 audience. 비우면 `aud`를 확인하지 않는다 | - |
| `OIDC_DISCOVERY_URL` | discovery 문서 주소. 공개 키(`jwks_uri`)와 `token_endpoint`를 여기서 읽는다 | issuer 아래의 `.well-known/openid-configuration` |
| (토큰의 `schema_id`) | 설정 값이 아니다. backend는 `schema_id` 클레임(비어 있지 않은 문자열)이 없는 토큰을 401로 거부한다. 인증 서버가 넣는다 ([인증 가이드](../guides/auth.ko.md)) | - |
| `OIDC_JWKS_CACHE_TTL_SECONDS` | discovery 문서와 공개 키의 캐시 TTL. 캐시에 없는 `kid`의 토큰이 오면 공개 키를 다시 받는다 | `3600` |
| `OIDC_JWT_ALGORITHMS` | 받는 토큰 서명 알고리즘. 여럿이면 콤마로 나눈다. 넣을 수 있는 값은 `RS256`, `RS384`, `RS512`, `ES256`, `ES384`, `ES512`, `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`이다. 비었거나 그 밖의 이름이 있으면 기동하지 않는다 ([토큰 검증](../guides/auth.ko.md#3-토큰-검증), [양자내성](../deployment/post-quantum.md)) | `RS256,RS384,RS512,ES256,ES384,ES512` |
| `MCP_RESOURCE` | MCP 서버의 공개 주소(resource). 보호 리소스 메타데이터의 `resource`로 알리고, MCP 클라이언트가 받는 토큰의 `aud`에 이 값이 있어야 한다 (예: `https://mcp.example.com`, `https://api.example.com/mcp`). `aud`에 이 값이 있는 토큰은 MCP 경로에서만 받고, 그 밖의 경로에서는 `401`이다. 비우면 MCP 서버(`/mcp`와 메타데이터)는 `404`이고 그 밖의 동작은 바뀌지 않는다. 쿼리·fragment·끝 `/`가 있거나 `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`와 같으면 기동하지 않는다 ([MCP 서버](../guides/mcp.ko.md)) | - |
| `MCP_READ_SCOPE` | MCP 경로에 필요한 scope. 목록·조회 도구는 이것만 있으면 된다 | `mcp:read` |
| `MCP_WRITE_SCOPE` | MCP 경로에서 데이터를 바꾸는 요청(만들기·바꾸기·지우기 도구)에 더 필요한 scope | `mcp:write` |
| `MCP_VISIBILITY_SCOPE` | 공개 범위 도구(`set_visibility`)에 쓰기 scope 대신 필요한 scope. 세 scope 이름은 공백·쉼표·큰따옴표·역슬래시 없는 출력 가능한 ASCII이고, `openid`·`offline`·`offline_access`가 아니고, 서로 달라야 기동한다 | `mcp:visibility` |
| `MCP_APP_URL` | 사용자가 미팅을 열고 약관에 동의하고 탈퇴를 취소하는 앱의 주소. 미팅 도구 결과의 공유 링크(`url`, `<주소>/meetings/<미팅 id>`)와 약관 미동의(`428`)·탈퇴 신청(`423`) 도구 오류의 `hint`에 넣는다. 비우면 `url`을 넣지 않고, `hint`는 주소 없이 안내한다. 공백·제어 문자 없는 http(s) 주소가 아니면 기동하지 않는다 ([MCP 서버](../guides/mcp.ko.md#4-권한)) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_URL` | 인증 서버의 `/identity/` 주소 (예: `https://auth.example.com/identity/`). 인증 서버의 관리 API를 이 아래 경로로 부른다. 회원 탈퇴 때 세션 폐기·identity 삭제, 게스트 identity 생성·삭제에 쓴다. 비우면 호출하지 않고, 파기한 계정의 identity 삭제는 설정될 때까지 남는다 | - |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID` | admin API 토큰을 받는 클라이언트의 id. 설정하면 admin 요청마다 issuer의 `token_endpoint`에서 `client_credentials`로 받은 토큰을 `Authorization: Bearer`로 싣는다. 비우면 헤더 없이 부른다 (관리 리스너) ([Kratos admin API](../guides/auth.ko.md#kratos-admin-api)) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET` | 그 클라이언트의 비밀 값 (`client_secret_post`로 보낸다) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE` | 토큰 요청의 `audience`. 세 값 중 하나라도 설정하면 세 값과 `OIDC_ISSUER_URL`이 모두 있어야 기동한다 | - |
| `GUEST_ENABLED` | 게스트 계정을 켠다. 켜면 `HIPSTER_TIMER_AUTH_ADMIN_URL`, `KRATOS_HOOK_JWT_AUDIENCE`, `KRATOS_HOOK_JWT_SUBJECTS`, `KRATOS_GUEST_SCHEMA_ID`, `TURNSTILE_SECRET_KEY`, `OIDC_ISSUER_URL`, `OIDC_AUDIENCE`가 없거나 `KRATOS_HOOK_JWT_AUDIENCE`가 `OIDC_AUDIENCE`와 같을 때 기동 실패하고, 끄면 `/v1/guests/*`·`/internal/kratos/hooks/*`는 404이고 게스트 토큰은 403 ([게스트 가이드](../guides/guest.ko.md)) | `False` |
| `KRATOS_GUEST_SCHEMA_ID` | Kratos의 게스트 identity schema id. 토큰의 `schema_id`가 이 값이면 게스트 | `guest` |
| `KRATOS_HOOK_JWT_AUDIENCE` | Kratos 훅 요청의 `Authorization: Bearer` 토큰의 `aud`에 있어야 하는 값. 토큰의 발급자·서명 키는 회원 토큰과 같다. `OIDC_AUDIENCE`와 달라야 한다 ([Kratos 훅](../guides/guest.ko.md#kratos-훅-internalkratoshooks)) | - |
| `KRATOS_HOOK_JWT_SUBJECTS` | 그 토큰의 `sub`로 받는 값(훅 호출용 클라이언트 id). 여럿이면 콤마로 나눈다 | - |
| `TURNSTILE_SECRET_KEY` | Cloudflare Turnstile 위젯의 비밀 키. 게스트 단계(이름 찾기, 생성, 자기 삭제)의 `X-Turnstile-Token` 헤더를 확인한다. Cloudflare 테스트 키로는 토큰을 한 번만 받는 기록을 하지 않는다. `GUEST_ENABLED=true`면 필수 | - |
| `TURNSTILE_VERIFY_URL` | Turnstile 토큰 확인 주소 | `https://challenges.cloudflare.com/turnstile/v0/siteverify` |
| `ACCOUNT_DELETION_GRACE_DAYS` | 탈퇴 신청 뒤 파기까지의 유예 기간(일) | `3` |
| `UNVERIFIED_SIGNUP_RETENTION_HOURS` | 이메일 인증을 마치지 않은 가입 정보를 계정 정리 때 지우기까지의 시간 | `24` |
| `ACCOUNT_PURGE_TOKEN` | `POST /internal/accounts/purge`의 `X-Purge-Token` 값. 비우면 그 엔드포인트는 404 | - |

> 📖 **상세 가이드**: [인증 가이드](../guides/auth.ko.md)

## 약관 동의

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `CONSENT_VERSION` | 동의받는 이용약관·개인정보처리방침의 버전(시행일). 바꾸면 모든 회원과 게스트가 다시 동의해야 한다 | `2026-11-19` |
| `CONSENT_ENFORCED` | 지금 동의해야 하는 버전에 동의하지 않은 회원과 게스트의 요청을 `428`로 막는다 | `True` |
| `CONSENT_NEXT_VERSION` | 예고하는 다음 약관의 버전. `CONSENT_NEXT_EFFECTIVE_AT`과 함께 설정하고 `CONSENT_VERSION`과 달라야 한다 | - |
| `CONSENT_NEXT_EFFECTIVE_AT` | 다음 약관의 시행 시각. 시간대를 포함한 ISO-8601(예: `2027-01-01T00:00:00+09:00`, `2026-12-31T15:00:00Z`, 날짜와 시각 사이 공백도 받는다)이어야 한다. 숫자(유닉스 시각)는 받지 않는다 | - |
| `CONSENT_NEXT_URL` | 바뀐 문서(또는 변경 내역) 주소. `http://`·`https://`만 받고, 공백이나 제어 문자가 든 주소는 받지 않는다 | - |
| `CONSENT_NEXT_REQUIRES_RECONSENT` | `True`면 시행 시각부터 `CONSENT_NEXT_VERSION`에 다시 동의해야 한다. `False`면 알리기만 하고 아무도 막지 않는다 | `True` |
| `CONSENT_NEXT_MESSAGE` | 클라이언트에 그대로 보여 줄 안내 문구 (1000자까지) | - |

다음 약관을 예고하면 시행 전에는 프로필 응답(`GET /v1/users/me`)과 게스트 동의 상태(`GET /v1/guests/me/consent`)의 `consent_notice`로 알리고, `CONSENT_NEXT_REQUIRES_RECONSENT`면 시행 시각부터 재배포 없이 동의할 버전이 `CONSENT_NEXT_VERSION`으로 바뀝니다. 예고 기간은 운영자가 정합니다. 앱은 예고 설정으로 처음 기동할 때 예고 내용과 그 시각을 `consent_announcement`에 남기고, 같은 버전의 내용을 바꾸면 이전 행을 두고 새 행을 더합니다. 시행 뒤에는 `CONSENT_VERSION`을 예고한 버전으로 바꾸고 `CONSENT_NEXT_*`를 지워도 결과가 같습니다. 맞지 않는 조합(버전과 시각 중 하나만, 시간대 없는 시각, 숫자 시각, 현재와 같은 버전, http(s)가 아니거나 공백·제어 문자가 든 주소, 버전 없이 주소·안내)은 기동을 실패시킵니다. 빈 값과 공백만 있는 값은 설정하지 않은 것으로 보고, 버전과 주소의 앞뒤 공백은 지웁니다. 안내 문구는 그대로 씁니다.

## 실시간 전달

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `REALTIME_BACKEND` | `inprocess`: 이 프로세스의 `/v1/ws/timers` 소켓으로 전달, `cloudflare`: realtime Worker로 push | `inprocess` |
| `REALTIME_PUSH_URL` | `cloudflare`: Worker의 push 엔드포인트 (예: `https://api.example.com/realtime/push`). 비우면 push하지 않음 | - |
| `REALTIME_WORKER_CLIENT_ID` | realtime Worker를 부르는 토큰을 받는 클라이언트의 id. 소켓 push와 알림 wake 요청에 issuer의 `token_endpoint`에서 `client_credentials`로 받은 토큰을 `Authorization: Bearer`로 싣는다. Worker의 `BACKEND_JWT_SUBJECTS`에 이 값이 있어야 한다 | - |
| `REALTIME_WORKER_CLIENT_SECRET` | 그 클라이언트의 비밀 값 (`client_secret_post`로 보낸다) | - |
| `REALTIME_WORKER_AUDIENCE` | 토큰 요청의 `audience`. Worker의 `BACKEND_JWT_AUDIENCE`와 같은 값이다. `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE`, `NOTIFICATION_DISPATCH_JWT_AUDIENCE` 중 하나와 같으면 기동하지 않는다 | - |

`ENVIRONMENT=production`에서 `REALTIME_BACKEND=cloudflare`인데 `REALTIME_PUSH_URL`, `REALTIME_WORKER_*` 세 값, `OIDC_ISSUER_URL` 중 하나라도 비어 있으면 기동이 실패합니다.

> 📖 **상세 가이드**: [실시간 전달](../development/realtime-adapter.ko.md)

!!! note "검증 이메일 저장"
    토큰에 `email_verified=true`와 `email` 클레임이 있으면, 백엔드는 이메일 기반 친구 추가를 위해
    정규화한 검증 이메일을 저장합니다. 이 값은 친구 추가 매칭용 인덱스로만 사용하며 사용자 검색,
    목록, API 응답에는 노출하지 않습니다. 별도 HMAC secret 설정은 두지 않습니다.

## Web Push

설치한 웹 앱과 브라우저로 보내는 푸시 알림입니다. VAPID 세 값 중 하나라도 비어 있으면 꺼지고, `GET /v1/push/config`의 `enabled`가 `false`입니다.

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `VAPID_PUBLIC_KEY` | 브라우저가 구독할 때 쓰는 공개 키 (URL-safe Base64) | - |
| `VAPID_PRIVATE_KEY` | `VAPID_PUBLIC_KEY`와 짝인 개인 키. 저장소에 두지 않는다 | - |
| `VAPID_SUBJECT` | 푸시 서버가 운영자에게 연락할 주소. 공백과 꺾쇠 없는 `mailto:` 주소나 `https://` 주소가 아니면 기동하지 않는다 | - |
| `APP_BASE_URL` | 알림을 눌렀을 때 열 프런트 주소. 공백·제어 문자 없는 http(s) 주소가 아니면 기동하지 않는다. 푸시를 켜면 필요하다 | - |
| `PUSH_ENDPOINT_ALLOWED_HOSTS` | 구독 endpoint로 받는 푸시 서버 호스트. 여럿이면 콤마로 나누고, `*.`으로 시작하면 그 아래의 모든 호스트다. 등록할 때와 보낼 때 모두 확인한다. 비우면 구독을 받지 않고, scheme·포트·경로가 붙는 등 호스트 이름이 아닌 항목이 있으면 기동하지 않는다 | `fcm.googleapis.com,updates.push.services.mozilla.com,*.push.apple.com,*.notify.windows.com` |
| `PUSH_SUBSCRIPTION_LIMIT` | 사용자당 구독 수(1 이상). 넘으면 가장 오래 등록되지 않은 구독부터 지운다 | `20` |
| `NOTIFICATION_INSTANT_HOURLY_LIMIT` | 받는 사람마다 한 시간에 보내는 즉시 알림(친구 요청·수락) 수(1 이상). 넘은 알림은 보내지 않고, 나중에 다시 보내지도 않는다 | `20` |
| `NOTIFICATION_WAKER` | 알림 발송을 깨우는 방식. `inprocess`: backend 프로세스가 시각에 맞춰 보낸다, `external`: 밖의 예약 서비스가 `POST /internal/notifications/dispatch`를 부를 때 보낸다. 다른 값이면 기동하지 않는다 | `inprocess` |
| `NOTIFICATION_WAKE_URL` | `external`: 다음에 보낼 시각을 알릴 예약 서비스의 http(s) 주소 (예: `https://api.example.com/realtime/wake`). 넣으면 `REALTIME_WORKER_*` 세 값과 `OIDC_ISSUER_URL`이 있어야 기동한다. 비우면 알리지 않는다 | - |
| `NOTIFICATION_DISPATCH_JWT_AUDIENCE` | `POST /internal/notifications/dispatch`의 `Authorization: Bearer` 토큰의 `aud`에 있어야 하는 값. 토큰의 발급자·서명 키는 회원 토큰과 같다. `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE`, `REALTIME_WORKER_AUDIENCE` 중 하나와 같으면 기동하지 않는다 | - |
| `NOTIFICATION_DISPATCH_JWT_SUBJECTS` | 그 토큰의 `sub`로 받는 값(예약 서비스의 클라이언트 id). 여럿이면 콤마로 나눈다. 둘 중 하나라도 비어 있으면 그 엔드포인트는 404 | - |

푸시를 켰는데 두 키가 짝이 아니거나 `APP_BASE_URL`이 비어 있으면 기동이 실패합니다.
`external`에서 알림을 보내려면 `NOTIFICATION_DISPATCH_JWT_*`가 필요합니다 ([푸시 알림](../development/notification.ko.md#62-external)).

키는 아래 명령으로 만듭니다. 출력한 두 줄을 환경 변수에 넣습니다. 키를 바꾸면 기존 구독으로는 보낼 수 없어 기기마다 다시 구독해야 합니다.

```bash
python scripts/generate_vapid_keys.py
```

## Rate Limiting

**HTTP Rate Limiting:**

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `RATE_LIMIT_ENABLED` | Rate Limiting 활성화 | `True` |
| `RATE_LIMIT_DEFAULT_WINDOW` | 기본 윈도우 크기 (초) | `60` |
| `RATE_LIMIT_DEFAULT_REQUESTS` | 윈도우당 기본 최대 요청 수 | `60` |

**WebSocket Rate Limiting:**

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `WS_RATE_LIMIT_ENABLED` | WebSocket Rate Limiting 활성화 | `True` |
| `WS_CONNECT_WINDOW` | 연결 제한 윈도우 (초) | `60` |
| `WS_CONNECT_MAX` | 윈도우당 최대 연결 수 | `10` |

> 📖 **상세 가이드**: [Rate Limiting 가이드](../development/rate-limit.ko.md)

## 프록시 설정 (Cloudflare / 신뢰할 수 있는 프록시) { #proxy-settings }

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `PROXY_FORCE` | 프록시 사용 강제 (직접 접근 차단) | `False` |
| `CF_ENABLED` | Cloudflare 프록시 모드 활성화 | `False` |
| `CF_IP_CACHE_TTL` | Cloudflare IP 목록 캐시 TTL (초) | `86400` |
| `TRUSTED_PROXY_IPS` | 신뢰할 수 있는 프록시 IP (쉼표 구분, CIDR 지원) | `""` |
| `ORIGIN_VERIFY_HEADER` | 출처 검증용 사용자 지정 헤더 이름 (선택) | `""` |
| `ORIGIN_VERIFY_SECRET` | 출처 검증 헤더의 시크릿 값 | `""` |

## CORS (Cross-Origin Resource Sharing)

| 변수 | 설명 | 기본값 |
|------|------|--------|
| `CORS_ALLOWED_ORIGINS` | 허용 Origin (쉼표 구분) | 개발 기본값 |
| `CORS_ALLOW_CREDENTIALS` | 자격 증명 허용 (쿠키 등) | `False` |
| `CORS_ALLOW_METHODS` | 허용 HTTP 메서드 (쉼표 구분) | `*` |
| `CORS_ALLOW_HEADERS` | 허용 헤더 (쉼표 구분) | `*` |

!!! warning "주의"
    `CORS_ALLOWED_ORIGINS="*"`와 `CORS_ALLOW_CREDENTIALS=true`는 함께 사용할 수 없습니다.

!!! tip "팁"
    WebSocket을 사용하는 경우 `CORS_ALLOWED_ORIGINS`에 `ws://` 또는 `wss://` URL을 반드시 포함하세요.

## .env 파일 예시

```bash
# 환경
ENVIRONMENT=development

# 데이터베이스
DATABASE_URL=sqlite:///./schedule.db

# 인증 (개발 - 비활성화)
OIDC_ENABLED=false

# Rate Limiting
RATE_LIMIT_ENABLED=true
RATE_LIMIT_DEFAULT_WINDOW=60
RATE_LIMIT_DEFAULT_REQUESTS=60

# 로깅
LOG_LEVEL=INFO
```

## 프로덕션 구성

프로덕션 배포에 대해서는 [프로덕션 가이드](../deployment/production.ko.md)를 참조하세요.
