# 프로덕션 배포 가이드

Hipster Timer Backend를 프로덕션 환경에 배포하기 위한 권장 설정 가이드입니다.

---

## 📋 목차

- [개요](#개요)
- [환경 설정](#환경-설정)
- [데이터베이스 설정](#데이터베이스-설정)
- [인증 설정 (OIDC)](#인증-설정-oidc)
- [Rate Limiting](#rate-limiting)
- [CORS 설정](#cors-설정)
- [프록시 / Cloudflare를 통한 애플리케이션 수준 보호](#프록시--cloudflare를-통한-애플리케이션-수준-보호)
- [Docker 배포](#docker-배포)
- [보안 체크리스트](#보안-체크리스트)
- [환경 변수 요약표](#환경-변수-요약표)

---

## 개요

프로덕션 환경 배포 시 반드시 고려해야 할 핵심 사항:

| 항목 | 개발 환경 | 프로덕션 환경 |
|------|-----------|---------------|
| 데이터베이스 | SQLite | **PostgreSQL** |
| 인증 | 비활성화 가능 | **OIDC 필수** |
| API 문서 | 활성화 | **비활성화** |
| 디버그 모드 | 활성화 | **비활성화** |
| CORS | 모든 origin 허용 | **특정 도메인만 허용** |
| WebSocket | `ws://` (로컬 개발용) | **`wss://` 필수** (암호화) |

---

## 환경 설정

### ENVIRONMENT 변수

`ENVIRONMENT=production`으로 설정하면 보안 관련 설정이 자동으로 적용됩니다:

```bash
ENVIRONMENT=production
```

**자동 적용되는 설정:**

| 설정 | 프로덕션 값 | 설명 |
|------|-------------|------|
| `DEBUG` | `False` | 디버그 모드 비활성화 |
| `OPENAPI_URL` | `""` (빈 문자열) | OpenAPI 스키마 비활성화 |
| `DOCS_URL` | `""` (빈 문자열) | Swagger UI 비활성화 |
| `REDOC_URL` | `""` (빈 문자열) | ReDoc 비활성화 |
| `GRAPHQL_ENABLE_PLAYGROUND` | `False` | GraphQL Sandbox 비활성화 |
| `GRAPHQL_ENABLE_INTROSPECTION` | `False` | GraphQL Introspection 비활성화 |

!!! warning "주의"
    이 설정들은 `ENVIRONMENT=production`일 때 자동으로 적용되며, 개별적으로 다른 값을 설정해도 무시됩니다.

### API 문서 수동 비활성화

프로덕션이 아닌 환경에서도 개별적으로 API 문서를 비활성화할 수 있습니다 (FastAPI 공식 문서 권장 방식):

```bash
# 모든 API 문서 비활성화
OPENAPI_URL="" DOCS_URL="" REDOC_URL="" uvicorn app.main:app

# Swagger UI만 비활성화 (ReDoc은 유지)
DOCS_URL="" uvicorn app.main:app
```

---

## 데이터베이스 설정

### PostgreSQL 권장

프로덕션 환경에서는 **PostgreSQL**을 사용하세요. SQLite는 개발 및 테스트 용도로만 사용해야 합니다.

```bash
# PostgreSQL 연결 문자열
DATABASE_URL=postgresql://username:password@hostname:5432/database_name
```

### 연결 풀 설정

PostgreSQL 사용 시 연결 풀 최적화 설정:

```bash
# 연결 풀 크기 (동시 연결 수)
POOL_SIZE=10

# 풀이 가득 찼을 때 추가로 허용할 연결 수
MAX_OVERFLOW=20

# 연결 유효성 검사 (권장: True)
DB_POOL_PRE_PING=true

# 연결 재활용 시간 (초, 기본: 3600)
DB_POOL_RECYCLE=3600
```

**트래픽에 따른 권장 설정:**

| 트래픽 수준 | POOL_SIZE | MAX_OVERFLOW |
|-------------|-----------|--------------|
| 소규모 (< 100 RPS) | 5 | 10 |
| 중규모 (100-500 RPS) | 10 | 20 |
| 대규모 (> 500 RPS) | 20 | 40 |

---

## 인증 설정 (OIDC)

프로덕션 환경에서는 **반드시** OIDC 인증을 활성화하세요.

### 필수 환경 변수

```bash
OIDC_ENABLED=true
OIDC_ISSUER_URL=https://api.example.com/auth/
OIDC_AUDIENCE=your-client-id
```

### JWKS 캐시 설정

```bash
# JWKS 캐시 TTL (기본: 3600초 = 1시간)
OIDC_JWKS_CACHE_TTL_SECONDS=3600
```

### Kratos 연동

Kratos를 사이드카로 함께 띄우면 backend가 `/auth/*`를 Kratos 공개 API로 프록시하고, Kratos 세션 토크나이저가 발급한 JWT를 검증합니다.

```bash
# Kratos public base_url과 같은 값 (끝 슬래시 포함)
OIDC_ISSUER_URL=https://api.example.com/auth/
OIDC_AUDIENCE=https://api.example.com
# Kratos 서명 키의 공개 JWKS (Kratos는 discovery가 없어 이 값으로 검증)
OIDC_JWKS='{"keys":[...]}'
# /auth/* 프록시 대상. 비우면 /auth/*는 404
KRATOS_PUBLIC_URL=http://127.0.0.1:4433
# 회원 탈퇴 때 세션 폐기·identity 삭제
KRATOS_ADMIN_URL=http://127.0.0.1:4434
```

프록시의 판정 순서와 응답 전체는 [`/auth` 프록시](../guides/auth-proxy.ko.md)에 있습니다.

Kratos의 클레임 매퍼는 모든 identity의 JWT에 `schema_id`를 넣어야 합니다. backend는 `schema_id`가 없는 토큰을 `401`로 거부합니다. 매퍼가 `schema_id`를 넣지 않던 배포에서는 매퍼를 먼저 바꾸고 tokenizer `ttl`(기본 10분)이 지난 뒤 backend를 배포합니다([인증 가이드](../guides/auth.ko.md)).

- `/auth` 접두사를 떼고 넘깁니다. 예: `/auth/sessions/whoami` → `http://127.0.0.1:4433/sessions/whoami`
- 넘기는 요청 헤더는 `X-Session-Token`, `Authorization`, `Accept`, `Content-Type`, `X-Forwarded-Host`, `X-Forwarded-Proto`, `Cf-Connecting-IP`뿐입니다.
- 쿠키는 쓰지 않습니다. 인증은 세션 토큰과 JWT로만 하므로 요청의 `Cookie`는 넘기지 않고, Kratos 응답의 `Set-Cookie`는 버립니다.
- 설정 제출(`POST /auth/self-service/settings`)은 메일로 받은 복구 코드로 만든 세션(`authentication_methods`의 마지막이 `code_recovery`)의 비밀번호 변경만 넘기고, 나머지는 403 `settings_require_email_recovery`로 거절합니다. 비밀번호가 새어도 메일 확인 없이 비밀번호·이메일을 바꾸거나 다른 소셜 계정을 연결해 계정을 차지하지 못하게 하기 위해서입니다. 확인을 위해 Kratos `whoami`를 한 번 더 부릅니다. `GUEST_ENABLED=true`면 게스트 세션의 `method: profile` 제출(이름 변경)도 넘기고, 바꿀 수 있는 항목은 Kratos 설정 훅이 정합니다. 같은 리소스의 다른 게스트가 쓰는 이름이면 넘기지 않고 409 `guest_name_taken`입니다.
- 로그인·가입·설정·인증·복구 제출 경로로 가는 요청의 쿼리 문자열에는 GET을 포함해 메서드와 상관없이 `flow`만 받습니다(키는 대소문자 구분 없이 비교). 인증 경로의 GET은 인증 메일의 링크처럼 `code`도 받습니다. 다른 키가 있으면 400 `invalid_request_body`로 거절합니다. Kratos가 쿼리 문자열의 제출 값도 읽기 때문에 본문만 검사해서는 넘길 값을 정할 수 없습니다.
- 로그인·가입·설정·인증·복구 제출(GET 밖)의 본문은 `Content-Type`이 `application/json`(키가 겹치지 않는 객체, 최상위 키에 `.` 없음, `traits`는 객체)이나 `application/x-www-form-urlencoded`(UTF-8, 키가 겹치지 않음, `traits` 필드 없음)인 것만 넘깁니다. 아니면 400 `invalid_request_body`입니다. Kratos는 이 밖의 표현에서도 제출 값을 읽습니다.
- 인증·복구 제출의 `email`이 `@guest.invalid`로 끝나면 넘기지 않고 400 `address_not_accepted`입니다.
- 로그인·가입·인증·복구 제출의 식별자(로그인 `identifier`, 가입 `traits.email`, 인증·복구 `email`)에 ASCII 밖의 문자가 있으면 넘기지 않고 400 `invalid_identifier`입니다.
- Kratos로 보낼 URL을 만들 수 없는 요청(퍼센트 인코딩을 푼 경로나 쿼리 문자열의 제어 문자, 65536자를 넘는 URL)은 넘기지 않고 400 `invalid_request_url`입니다.
- `GUEST_ENABLED=true`면 로그인 제출의 `identifier`가 `@guest.invalid`로 끝날 때와 게스트 세션의 설정 제출일 때 `X-Turnstile-Token` 헤더의 토큰을 확인한 뒤 넘깁니다. 토큰이 없거나, 거절되거나, 이미 쓴 토큰이면 403 `guest_verification_failed`, 확인할 수 없으면 503 `guest_verification_unavailable`입니다. 이 헤더는 Kratos에 넘기지 않습니다.
- `/auth`로 가는 GET 밖의 요청과 제출 경로로 가는 GET은 IP당 분당 60회이고, 토큰이 있어도 IP로 셉니다. 로그인·가입·인증·복구 제출은 같은 IP에서 같은 식별자(로그인 식별자, 이메일)로 분당 5회까지입니다. GET 밖의 설정 제출은 IP로 세지 않고, 세션 확인을 통과한 뒤 identity당 분당 10회입니다(`app/ratelimit/config.py`의 `AUTH_*` 규칙).
- 소셜 로그인·가입 제출(`method: oidc`)에서는 클라이언트가 보낸 `traits.email`을 버립니다. 이메일은 제공자가 검증해 준 값만 씁니다. 키가 겹쳐 `method`를 하나로 읽을 수 없는 본문은 400으로 거절합니다.
- CORS는 backend가 응답합니다(Kratos CORS는 끕니다). 브라우저 앱의 origin을 `CORS_ALLOWED_ORIGINS`에 넣습니다.

#### 게스트 계정

게스트 계정은 `GUEST_ENABLED=true`, Kratos 설정(게스트 schema, 클레임 매퍼의 `schema_id`, 로그인·설정 훅, 앞단을 거치지 않고 출처 확인을 쓰는 backend에 닿는 배포에서는 훅의 `headers`), 인증 서버가 훅 요청에 싣는 훅 토큰, Cloudflare Turnstile을 함께 갖춰야 켜집니다. 설정 전체와 확인 절차는 [게스트 계정 설정 (Kratos)](kratos-guest.ko.md)에 있습니다.

```bash
GUEST_ENABLED=true
KRATOS_HOOK_JWT_AUDIENCE=kratos-hooks   # 훅 토큰의 aud. OIDC_AUDIENCE와 다른 값
KRATOS_HOOK_JWT_SUBJECTS=<훅 호출용 클라이언트의 id>
TURNSTILE_SECRET_KEY=<Turnstile 비밀 키>   # 없으면 기동하지 않는다
```

#### 메일 발송 (courier 잡)

Kratos 메일은 Cloud Run 잡이 보냅니다. 가입, 인증·복구 코드 요청, 설정 변경 제출이 성공하면 backend가 응답하기 전에 `KRATOS_COURIER_JOB` 실행을 요청하고, 접수까지만 기다립니다.

```bash
KRATOS_COURIER_JOB=projects/<project>/locations/<region>/jobs/kratos-courier
```

- 실행 중인 courier와 겹치지 않게 하는 것과 처리 중에 멈춘 메일 복구는 잡이 맡습니다. backend는 요청마다 실행을 요청합니다.
- 실패해도 요청은 실패하지 않습니다. 로그에만 남습니다.
- 런타임 서비스 계정에 잡의 `roles/run.developer`가 필요합니다. 토큰은 메타데이터 서버에서 받습니다.

#### 회원 탈퇴 파기

탈퇴 신청 뒤 `ACCOUNT_DELETION_GRACE_DAYS`(기본 3일)가 지난 계정은 `POST /internal/accounts/purge`가 지웁니다. 스케줄러가 하루 한 번 호출합니다. 같은 실행이 가입 뒤 `UNVERIFIED_SIGNUP_RETENTION_HOURS`(기본 24시간)가 지나도 이메일을 인증하지 않은 가입 정보도 Kratos에서 지웁니다. 게스트 기간이 끝났거나(`EXPIRED`) 없는(`MISSING`) 리소스의 게스트도 `GUEST_ENABLED`와 상관없이 폐기합니다([게스트 가이드](../guides/guest.ko.md#수명-주기)).

```bash
ACCOUNT_PURGE_TOKEN=<무작위 값>   # 호출할 때 X-Purge-Token 헤더로 보낸다. 비우면 404
```

- 응답은 `{"purged": 지운 계정 수, "kratos_pending": Kratos identity 삭제가 남은 계정 수, "unverified_removed": 지운 미인증 가입 수, "guests_discarded": 폐기한 게스트 수}`입니다. 삭제가 남은 회원 identity는 다음 호출이 다시 지웁니다.
- `guests_discarded`는 게스트 행을 지운 수입니다. 게스트의 Kratos identity 삭제가 실패해도 세고, 그 identity는 다시 지우지 않습니다(로그에 남는다).
- `ORIGIN_VERIFY_HEADER`를 쓰면 스케줄러 요청에도 그 헤더를 붙입니다.
- 로그인·가입·탈퇴 신청·취소·파기는 stdout에 `{"audit": "account_access", "event", "identity_id", "ip", "at"}` JSON 한 줄로 남습니다. 보존 기간은 로그 설정에서 정합니다.

> 📖 **상세 가이드**: [Authentication Guide](../guides/auth.ko.md)

---

## Rate Limiting

프로덕션 환경에서는 Rate Limiting을 **반드시 활성화**하세요.

```bash
RATE_LIMIT_ENABLED=true
RATE_LIMIT_DEFAULT_WINDOW=60    # 60초 윈도우
RATE_LIMIT_DEFAULT_REQUESTS=60  # 윈도우당 최대 60 요청
```

**사용 패턴에 따른 권장 설정:**

| 사용 패턴 | WINDOW | REQUESTS |
|-----------|--------|----------|
| 일반 웹앱 | 60 | 60 |
| API 중심 서비스 | 60 | 120 |
| 제한적 공개 API | 60 | 30 |

> 📖 **상세 가이드**: [Rate Limiting Guide](../development/rate-limit.ko.md)

---

## CORS 설정

!!! note "참고"
    프로덕션에서는 **와일드카드(`*`) 사용을 피하고** 명시적으로 도메인을 지정하세요. WebSocket 사용 시 `wss://` URL도 포함해야 합니다.

### 프로덕션 권장 설정

```bash
# 허용할 도메인 + WebSocket origin (콤마로 구분)
# HTTPS + wss:// 필수 (ws://는 프로덕션에서 사용 금지)
CORS_ALLOWED_ORIGINS=https://app.example.com,https://www.example.com,wss://api.example.com

# 자격 증명(쿠키, Authorization 헤더) 허용
CORS_ALLOW_CREDENTIALS=true

# 허용할 HTTP 메서드
CORS_ALLOW_METHODS=GET,POST,PUT,PATCH,DELETE,OPTIONS

# 허용할 헤더
CORS_ALLOW_HEADERS=Authorization,Content-Type,X-Session-Token,X-Turnstile-Token
```

!!! warning "주의"
    **CORS**: `CORS_ALLOWED_ORIGINS="*"`와 `CORS_ALLOW_CREDENTIALS=true`는 **함께 사용할 수 없습니다**. credentials를 허용하려면 반드시 특정 origin을 지정해야 합니다.

!!! warning "주의"
    **WebSocket**: 타이머 등 실시간 기능이 WebSocket(`/v1/ws/timers`)을 사용합니다. WebSocket 연결이 동작하려면 `CORS_ALLOWED_ORIGINS`에 **반드시** WebSocket URL을 포함해야 합니다. 프로덕션에서는 **`wss://`(암호화)만 사용**하세요. `ws://`는 평문 전송이므로 프로덕션에서 사용할 이유가 없습니다.

---

## 프록시 / Cloudflare를 통한 애플리케이션 수준 보호

애플리케이션 앞단에 **리버스 프록시**(Nginx, HAProxy 등) 또는 **Cloudflare**를 두고, README의 [Proxy Settings (Cloudflare / Trusted Proxy)](https://github.com/onprem-hipster-timer/backend#proxy-settings-cloudflare--trusted-proxy) 옵션을 설정하면 **애플리케이션 수준**에서 추가 보호를 할 수 있습니다.

### README에서 다루는 옵션 요약

| 변수 | 설명 |
|------|------|
| `PROXY_FORCE` | 프록시 경유만 허용, 직접 접속 차단 |
| `CF_ENABLED` | Cloudflare 프록시 모드 (실제 클라이언트 IP는 `CF-Connecting-IP` 사용) |
| `TRUSTED_PROXY_IPS` | 신뢰할 프록시/로드밸런서 IP(CIDR 지원) |
| `ORIGIN_VERIFY_HEADER` / `ORIGIN_VERIFY_SECRET` | 프록시가 붙이는 비밀 헤더로 오리진 검증 (선택) |

### 이렇게 할 때 얻는 보호

- **Rate Limiting**: 실제 클라이언트 IP 기준으로 제한이 적용되어, 프록시 IP 하나로 묶이지 않음.
- **직접 접속 차단**: `PROXY_FORCE=true`로 두면 Cloudflare/신뢰 프록시를 거치지 않은 요청은 차단되어, 백엔드가 인터넷에 직접 노출되지 않음.
- **오리진 검증**: `ORIGIN_VERIFY_*`로 프록시만 알고 있는 비밀 헤더를 검증하면, 프록시를 우회한 직접 요청을 애플리케이션에서 거부할 수 있음.

Cloudflare 사용 시에는 `CF_ENABLED=true`, `PROXY_FORCE=true`를 권장하고, 로드밸런서 뒤에 둘 경우 해당 대역을 `TRUSTED_PROXY_IPS`에 포함시키세요. 자세한 설정과 주의사항은 저장소 루트의 **README.md** — **Configuration** > **Proxy Settings (Cloudflare / Trusted Proxy)** 를 참고하세요.

---

## Docker 배포

### GHCR에서 이미지 받기

```bash
# 최신 이미지
docker pull ghcr.io/onprem-hipster-timer/backend:latest

# 특정 버전
docker pull ghcr.io/onprem-hipster-timer/backend:v2026.01.13-f81a7c0
```

### 단일 컨테이너 실행

```bash
docker run -d \
  --name hipster-timer-backend \
  -p 2614:2614 \
  -e ENVIRONMENT=production \
  -e DATABASE_URL=postgresql://user:password@db-host:5432/hipster_timer \
  -e OIDC_ENABLED=true \
  -e OIDC_ISSUER_URL=https://api.example.com/auth/ \
  -e OIDC_AUDIENCE=hipster-timer-frontend \
  -e CORS_ALLOWED_ORIGINS=https://app.example.com,wss://api.example.com \
  -e CORS_ALLOW_CREDENTIALS=true \
  ghcr.io/onprem-hipster-timer/backend:latest
```

### Docker Compose (PostgreSQL 포함)

프로덕션용 `compose.production.yaml` 예시:

```yaml
services:
  backend:
    image: ghcr.io/onprem-hipster-timer/backend:latest
    restart: always
    ports:
      - "2614:2614"
    environment:
      - ENVIRONMENT=production
      - DATABASE_URL=postgresql://hipster:${DB_PASSWORD}@db:5432/hipster_timer
      - OIDC_ENABLED=true
      - OIDC_ISSUER_URL=${OIDC_ISSUER_URL}
      - OIDC_AUDIENCE=${OIDC_AUDIENCE}
      - CORS_ALLOWED_ORIGINS=${CORS_ALLOWED_ORIGINS}
      - CORS_ALLOW_CREDENTIALS=true
      - RATE_LIMIT_ENABLED=true
    depends_on:
      db:
        condition: service_healthy

  db:
    image: postgres:16-alpine
    restart: always
    environment:
      - POSTGRES_USER=hipster
      - POSTGRES_PASSWORD=${DB_PASSWORD}
      - POSTGRES_DB=hipster_timer
    volumes:
      - postgres-data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD", "pg_isready", "-U", "hipster"]
      interval: 10s
      timeout: 5s
      retries: 5

volumes:
  postgres-data:
```

**.env 파일:**

```bash
DB_PASSWORD=your-secure-password-here
OIDC_ISSUER_URL=https://api.example.com/auth/
OIDC_AUDIENCE=hipster-timer-frontend
CORS_ALLOWED_ORIGINS=https://app.example.com,wss://api.example.com
```

**실행:**

```bash
docker compose -f compose.production.yaml up -d
```

### Cloud Run 자동 배포 (GitHub Actions)

`main`에서 이미지 빌드(`Build and Push Docker Image`)가 성공하면 `.github/workflows/deploy.yml`이 그 커밋의 이미지를 Cloud Run에 배포합니다. 이미지에는 커밋 sha 태그(`sha-<커밋 sha>`)가 붙고, 배포는 이 태그의 digest로 고정합니다.

1. 지금 `api`가 돌리는 이미지와 새 이미지의 커밋(`org.opencontainers.image.revision`)을 비교해, 그 사이 `alembic/`·`alembic.ini` 변경이 있는지 봅니다. 어느 쪽 커밋이든 알 수 없으면 변경이 있다고 봅니다.
2. 변경이 있으면 `migrate` 잡이 environment `database-migration`의 승인을 기다립니다. 승인하면 `app-migrate` 잡의 이미지를 바꾸고 실행해 끝날 때까지 기다립니다. 거부하면 `api`도 바꾸지 않습니다.
3. 마이그레이션이 성공했거나 필요 없으면 `api` 서비스의 `api` 컨테이너 이미지를 바꿉니다.

- 마이그레이션은 승인 없이 돌지 않습니다. 저장소 Settings > Environments의 `database-migration`에 required reviewers를 걸어 둡니다. 이 규칙이 없으면 배포가 멈춥니다(environment를 처음 참조하면 GitHub가 승인 없는 환경을 만들기 때문입니다).
- 승인을 기다리는 동안 뒤에 온 배포는 대기합니다(`concurrency`).
- GCP 로그인은 Workload Identity Federation(키 없음)입니다. infra가 `main`의 이 파일 하나만 배포 계정(`gha-backend-deployer`)을 쓰게 허용하므로 경로나 이름을 바꾸면 로그인이 거부됩니다.
- 저장소 변수 `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_DEPLOY_WIF_PROVIDER`, `GCP_DEPLOYER_SA`가 없으면 배포를 건너뜁니다. 값과 배포 계정의 권한 범위는 infra README "CI 배포"에 있습니다.
- 다시 배포하거나 되돌릴 때는 Actions에서 `Deploy to Cloud Run`을 수동 실행하고 버전 태그(예: `v2026.11.04-fcb420a`)를 줍니다.
- `main`에 머지하면 배포되므로 `main` 보호 규칙을 켜 둡니다.

---

## 보안 체크리스트

프로덕션 배포 전 반드시 확인하세요:

### 필수 항목

- [ ] `ENVIRONMENT=production` 설정
- [ ] PostgreSQL 데이터베이스 사용
- [ ] OIDC 인증 활성화 (`OIDC_ENABLED=true`)
- [ ] OIDC Issuer URL 및 Audience 설정
- [ ] CORS에서 와일드카드(`*`) 제거, 명시적 도메인 지정
- [ ] CORS에 WebSocket origin(`wss://your-api-domain`) 포함
- [ ] Rate Limiting 활성화
- [ ] HTTPS를 통한 접근 (리버스 프록시 설정)
- [ ] WebSocket은 **`wss://`만 사용** (프로덕션에서 `ws://` 금지)

### 권장 항목

- [ ] 데이터베이스 연결 풀 최적화
- [ ] 로그 레벨 설정 (`LOG_LEVEL=WARNING` 또는 `ERROR`)
- [ ] 컨테이너 헬스체크 설정
- [ ] 자동 재시작 정책 설정 (`restart: always`)
- [ ] 데이터베이스 백업 정책 수립
- [ ] 모니터링/알림 시스템 연동

### 보안 고려사항

- [ ] 데이터베이스 비밀번호는 환경 변수 또는 시크릿 매니저 사용
- [ ] 컨테이너는 non-root 사용자로 실행 (기본 설정됨)
- [ ] 불필요한 포트 노출 금지
- [ ] 정기적인 이미지 업데이트 (보안 패치)

---

## 환경 변수 요약표

### 필수 환경 변수 (프로덕션)

| 변수 | 프로덕션 권장값 | 설명 |
|------|-----------------|------|
| `ENVIRONMENT` | `production` | 프로덕션 모드 활성화 |
| `DATABASE_URL` | `postgresql://...` | PostgreSQL 연결 문자열 |
| `OIDC_ENABLED` | `true` | OIDC 인증 활성화 |
| `OIDC_ISSUER_URL` | Provider URL | OIDC Provider Issuer URL |
| `OIDC_AUDIENCE` | Client ID | 토큰 검증용 Client ID |
| `CORS_ALLOWED_ORIGINS` | 명시적 도메인 + `wss://` | 허용할 프론트엔드/WebSocket origin (예: `https://app.example.com,wss://api.example.com`) |

### 선택 환경 변수

| 변수 | 기본값 | 프로덕션 권장값 | 설명 |
|------|--------|-----------------|------|
| `POOL_SIZE` | `5` | `10` | DB 연결 풀 크기 |
| `MAX_OVERFLOW` | `10` | `20` | 초과 연결 수 |
| `DB_POOL_PRE_PING` | `true` | `true` | 연결 유효성 검사 |
| `DB_POOL_RECYCLE` | `3600` | `3600` | 연결 재활용 시간(초) |
| `LOG_LEVEL` | `INFO` | `WARNING` | 로그 레벨 |
| `OPENAPI_URL` | `/openapi.json` | `""` (자동) | OpenAPI 스키마 URL |
| `DOCS_URL` | `/docs` | `""` (자동) | Swagger UI URL |
| `REDOC_URL` | `/redoc` | `""` (자동) | ReDoc URL |
| `RATE_LIMIT_ENABLED` | `true` | `true` | Rate Limit 활성화 |
| `RATE_LIMIT_DEFAULT_WINDOW` | `60` | `60` | 윈도우 크기(초) |
| `RATE_LIMIT_DEFAULT_REQUESTS` | `60` | `60` | 윈도우당 요청 수 |
| `CORS_ALLOW_CREDENTIALS` | `false` | `true` | 자격 증명 허용 |
| `CORS_ALLOW_METHODS` | `*` | 명시적 지정 | 허용 HTTP 메서드 |
| `CORS_ALLOW_HEADERS` | `*` | 명시적 지정 | 허용 헤더 |
| `OIDC_JWKS_CACHE_TTL_SECONDS` | `3600` | `3600` | JWKS 캐시 TTL |

### 프로덕션 .env 파일 예시

```bash
# 환경
ENVIRONMENT=production

# 데이터베이스
DATABASE_URL=postgresql://hipster:secure-password@localhost:5432/hipster_timer
POOL_SIZE=10
MAX_OVERFLOW=20

# 인증
OIDC_ENABLED=true
OIDC_ISSUER_URL=https://api.example.com/auth/
OIDC_AUDIENCE=hipster-timer-frontend

# CORS (HTTP/HTTPS + WebSocket wss:// 필수)
CORS_ALLOWED_ORIGINS=https://app.example.com,https://www.example.com,wss://api.example.com
CORS_ALLOW_CREDENTIALS=true
CORS_ALLOW_METHODS=GET,POST,PUT,PATCH,DELETE,OPTIONS
CORS_ALLOW_HEADERS=Authorization,Content-Type,X-Session-Token,X-Turnstile-Token

# Rate Limiting
RATE_LIMIT_ENABLED=true
RATE_LIMIT_DEFAULT_WINDOW=60
RATE_LIMIT_DEFAULT_REQUESTS=60

# 로깅
LOG_LEVEL=WARNING
```

---

## 관련 문서

- [Authentication Guide](../guides/auth.ko.md) - 프론트엔드 인증 통합 가이드
- [Rate Limiting Guide](../development/rate-limit.ko.md) - Rate Limiting 상세 가이드
