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

인증 서버의 설치는 [설치](https://onprem-hipster-timer.github.io/auth/start/install/)에, 운영 중인 Kratos의 계정을 인증 서버로 옮기는 순서는 [기존 Kratos 이전](https://onprem-hipster-timer.github.io/auth/start/migration/)에 있습니다.

### 필수 환경 변수

```bash
OIDC_ENABLED=true
# 토큰의 iss와 같은 값. 인증 서버의 공개 주소 뒤에 / 를 붙인다
OIDC_ISSUER_URL=https://auth.example.com/
# 앱 클라이언트를 등록할 때 정한 audience
OIDC_AUDIENCE=app-api
```

### JWKS 캐시 설정

```bash
# discovery 문서와 공개 키의 캐시 TTL (기본 3600초 = 1시간)
OIDC_JWKS_CACHE_TTL_SECONDS=3600
```

### Kratos admin API

회원 탈퇴의 세션 만료·계정 삭제, 미인증 가입 정리, 게스트 계정 생성·삭제에 씁니다. 비우면 부르지 않습니다.

```bash
# 인증 서버의 /identity/ 주소
HIPSTER_TIMER_AUTH_ADMIN_URL=https://auth.example.com/identity/
# admin API 토큰을 받는 클라이언트 (관리 리스너로 부르면 세 값을 비운다)
HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID=<클라이언트 id>
HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET=<클라이언트 비밀 값>
HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE=<admin API audience>
```

세 값 중 하나라도 설정했으면 세 값과 `OIDC_ISSUER_URL`이 모두 있어야 기동합니다. 클라이언트 등록 값과 관리 리스너 주소는 [인증 가이드](../guides/auth.ko.md#kratos-admin-api)에 있습니다.

계정을 지우기 전에 같은 admin API로 그 계정의 OAuth2 승인과 로그인 세션을 폐기합니다.

- `HIPSTER_TIMER_AUTH_ADMIN_URL` 아래의 `DELETE /admin/oauth2/auth/sessions/consent?subject={id}&all=true`와 `DELETE /admin/oauth2/auth/sessions/login?subject={id}`를 부릅니다.
- 인증 서버가 이 두 경로를 identity 경로와 같은 토큰으로 받아야 합니다([관리 API](https://onprem-hipster-timer.github.io/auth/features/admin-api/)).
- 폐기가 실패하면 계정을 지우지 않습니다. 탈퇴 계정은 다음 파기 실행에서 다시 지웁니다.

#### 게스트 계정

게스트 계정은 `GUEST_ENABLED=true`, 인증 서버의 게스트 설정([게스트](https://onprem-hipster-timer.github.io/auth/features/guest/)), Cloudflare Turnstile을 함께 갖춰야 켜집니다.

```bash
GUEST_ENABLED=true
KRATOS_HOOK_JWT_AUDIENCE=kratos-hooks   # 훅 토큰의 aud. OIDC_AUDIENCE와 다른 값
KRATOS_HOOK_JWT_SUBJECTS=<훅 호출용 클라이언트의 id>
TURNSTILE_SECRET_KEY=<Turnstile 비밀 키>
```

- `HIPSTER_TIMER_AUTH_ADMIN_URL`, `KRATOS_HOOK_JWT_AUDIENCE`, `KRATOS_HOOK_JWT_SUBJECTS`, `KRATOS_GUEST_SCHEMA_ID`, `TURNSTILE_SECRET_KEY`, `OIDC_ISSUER_URL`, `OIDC_AUDIENCE` 중 하나라도 비어 있거나 `KRATOS_HOOK_JWT_AUDIENCE`가 `OIDC_AUDIENCE`와 같으면 기동하지 않습니다.
- 인증 서버의 `KRATOS_HOOK_URL`에는 backend의 `/internal/kratos/hooks` 주소를 넣습니다. 훅 요청의 토큰 확인과 응답은 [게스트 가이드](../guides/guest.ko.md#kratos-훅-internalkratoshooks)에 있습니다.
- Turnstile 위젯의 사이트 키는 클라이언트에, 비밀 키는 `TURNSTILE_SECRET_KEY`에 넣습니다. backend에서 `challenges.cloudflare.com`으로 나가는 HTTPS가 열려 있어야 합니다.
- `CORS_ALLOW_HEADERS`를 목록으로 정했다면 `X-Turnstile-Token`을 넣습니다.

#### 회원 탈퇴 파기

탈퇴 신청 뒤 `ACCOUNT_DELETION_GRACE_DAYS`(기본 3일)가 지난 계정은 `POST /internal/accounts/purge`가 지웁니다. 스케줄러가 하루 한 번 호출합니다. 같은 실행이 가입 뒤 `UNVERIFIED_SIGNUP_RETENTION_HOURS`(기본 24시간)가 지나도 이메일을 인증하지 않은 가입 정보도 Kratos에서 지웁니다. 게스트 기간이 끝났거나(`EXPIRED`) 없는(`MISSING`) 리소스의 게스트도 `GUEST_ENABLED`와 상관없이 폐기합니다([게스트 가이드](../guides/guest.ko.md#수명-주기)).

```bash
ACCOUNT_PURGE_TOKEN=<무작위 값>   # 호출할 때 X-Purge-Token 헤더로 보낸다. 비우면 404
```

- 응답은 `{"purged": 지운 계정 수, "kratos_pending": Kratos identity 삭제가 남은 계정 수, "unverified_removed": 지운 미인증 가입 수, "guests_discarded": 폐기한 게스트 수}`입니다. 삭제가 남은 회원 identity는 다음 호출이 다시 지웁니다.
- `guests_discarded`는 게스트 행을 지운 수입니다. 게스트의 Kratos identity 삭제가 실패해도 세고, 그 identity는 다시 지우지 않습니다(로그에 남는다).
- `ORIGIN_VERIFY_HEADER`를 쓰면 스케줄러 요청에도 그 헤더를 붙입니다.
- 탈퇴 신청·취소·파기와 미인증 가입 삭제는 stdout에 `{"audit": "account_access", "event", "identity_id", "ip", "at"}` JSON 한 줄로 남습니다. 보존 기간은 로그 설정에서 정합니다.

> 📖 **상세 가이드**: [Authentication Guide](../guides/auth.ko.md)

### MCP 서버

MCP 클라이언트가 일정과 할 일을 쓰게 하려면 `MCP_RESOURCE`에 MCP 서버의 공개 주소를 넣습니다. 끝에 `/`를 붙이지 않습니다.

```bash
MCP_RESOURCE=https://mcp.example.com   # 또는 앞단 없이 https://api.example.com/mcp
```

인증 서버에는 MCP 클라이언트가 이 값을 `resource`로 보내 토큰을 받을 수 있게 등록합니다([인증 서버 문서](https://onprem-hipster-timer.github.io/auth/)).

경로 없는 공개 주소를 쓰면 앞단이 두 경로를 backend로 넘깁니다.

- `https://mcp.example.com` (`POST`) → backend `/mcp`
- `https://mcp.example.com/.well-known/oauth-protected-resource` → backend `/.well-known/oauth-protected-resource/mcp`

`ORIGIN_VERIFY_HEADER`를 쓰면 두 경로 모두에 그 헤더를 붙입니다. 브라우저에서 접속하는 MCP 클라이언트는 그 출처를 `CORS_ALLOWED_ORIGINS`에 넣습니다.

> 📖 **상세 가이드**: [MCP 서버](../guides/mcp.ko.md)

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
CORS_ALLOW_HEADERS=Authorization,Content-Type,X-Turnstile-Token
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
  -e OIDC_ISSUER_URL=https://auth.example.com/ \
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
OIDC_ISSUER_URL=https://auth.example.com/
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
| `OIDC_ISSUER_URL` | 인증 서버 공개 주소 + `/` | 토큰의 `iss`와 같은 값 |
| `OIDC_AUDIENCE` | 등록한 audience | 토큰의 `aud`에 있어야 하는 값 |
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
| `OIDC_JWT_ALGORITHMS` | `RS256,RS384,RS512,ES256,ES384,ES512` | 인증 서버가 쓰는 알고리즘만 | 받는 토큰 서명 알고리즘 (콤마 구분, `ML-DSA-44`·`ML-DSA-65`·`ML-DSA-87` 포함, [양자내성](post-quantum.md)) |
| `MCP_RESOURCE` | - | MCP 서버의 공개 주소 (MCP를 쓸 때, 끝 `/` 없이) | MCP 서버의 resource이자 MCP 토큰의 `aud` ([MCP 서버](../guides/mcp.ko.md)) |
| `HIPSTER_TIMER_AUTH_ADMIN_URL` | - | 인증 서버의 `/identity/` 주소 | 인증 서버의 관리 API 주소 |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID` | - | 클라이언트 id | admin API 토큰을 받는 클라이언트 |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET` | - | 클라이언트 비밀 값 | 그 클라이언트의 비밀 값 |
| `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE` | - | admin API audience | admin API 토큰 요청의 audience |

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
OIDC_ISSUER_URL=https://auth.example.com/
OIDC_AUDIENCE=hipster-timer-frontend

# CORS (HTTP/HTTPS + WebSocket wss:// 필수)
CORS_ALLOWED_ORIGINS=https://app.example.com,https://www.example.com,wss://api.example.com
CORS_ALLOW_CREDENTIALS=true
CORS_ALLOW_METHODS=GET,POST,PUT,PATCH,DELETE,OPTIONS
CORS_ALLOW_HEADERS=Authorization,Content-Type,X-Turnstile-Token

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
