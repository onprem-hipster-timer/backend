# 인증 가이드

backend는 OIDC Resource Server입니다. 계정, 로그인, 토큰 발급은 [인증 서버](https://onprem-hipster-timer.github.io/auth/)가 맡고, backend는 인증 서버가 발급한 JWT 액세스 토큰을 검증합니다.

## 1. 인증 구조

```mermaid
sequenceDiagram
    autonumber
    participant FE as 클라이언트
    participant AU as 인증 서버
    participant API as backend

    FE->>AU: 로그인 (인가 코드 Flow)
    AU-->>FE: 액세스 토큰 (JWT)
    FE->>API: API 요청<br/>+ Authorization: Bearer JWT
    API->>AU: discovery · jwks_uri<br/>(캐시)
    API->>API: 서명 · iss · aud · exp ·<br/>sub · schema_id 검증
    API-->>FE: 응답
```

| 일 | 인증 서버 | backend |
|----|-----------|---------|
| 계정, 비밀번호, 이메일 인증, 로그인, 세션 | 맡는다 | 저장하지 않는다 |
| 액세스 토큰 발급과 갱신 | 서명해 발급한다 | 서명과 클레임을 검증한다 |
| 사용자 데이터 | 없다 | `owner_id`(JWT의 `sub`)로 격리해 저장한다 |
| 표시 프로필(이름, 아바타) | 원본 (계정 정보) | JWT 클레임으로 받아 `UserProfile`에 맞춘다 |
| 회원 탈퇴 | 세션과 계정이 지워진다 | [Kratos admin API](#kratos-admin-api)로 세션 만료와 계정 삭제를 요청하고 데이터를 파기한다 |
| [게스트 계정](guest.ko.md) | 게스트 계정의 로그인 | admin API로 게스트 계정을 만들고 지운다. 리소스와의 연결, 접근 판정, Kratos 훅 응답 |

인증 서버의 설치와 연동은 인증 서버 문서에 있습니다.

| 할 일 | 인증 서버 문서 |
|-------|----------------|
| 인증 서버 설치 | [설치](https://onprem-hipster-timer.github.io/auth/start/install/) |
| 운영 중인 Kratos의 계정 이전 | [기존 Kratos 이전](https://onprem-hipster-timer.github.io/auth/start/migration/) |
| backend가 맞출 issuer, audience, 클레임 | [애플리케이션 서버](https://onprem-hipster-timer.github.io/auth/integrate/server/) |
| 앱의 로그인, 토큰 갱신, 로그아웃 | [클라이언트 앱](https://onprem-hipster-timer.github.io/auth/integrate/client/) |
| 앱 클라이언트 등록 | [클라이언트 등록](https://onprem-hipster-timer.github.io/auth/integrate/registration/) |
| 로그인 순서 | [로그인](https://onprem-hipster-timer.github.io/auth/flow/login/) |
| 토큰에 든 클레임 | [토큰 클레임](https://onprem-hipster-timer.github.io/auth/features/clients/#토큰-클레임) |

### 용어

| 용어 | 설명 |
|------|------|
| **인증 서버** | 계정, 로그인, 토큰 발급을 맡는 서버 |
| **issuer** | 토큰의 `iss`. 인증 서버의 공개 주소 뒤에 `/`를 붙인 값 |
| **audience** | 토큰의 `aud`에 있어야 하는 값. 앱 클라이언트를 등록할 때 정한다 |
| **액세스 토큰** | 인증 서버가 발급한 JWT. API 요청의 `Authorization: Bearer`로 보낸다 |
| **JWKS** | JWT 서명 검증에 쓰는 공개 키. issuer의 discovery 문서가 가리키는 `jwks_uri`에서 받는다 |
| **sub claim** | JWT 내 사용자 고유 식별자(Kratos identity id), 데이터 소유권(owner_id)에 사용 |
| **schema_id claim** | Kratos identity schema id. 회원과 [게스트 계정](guest.ko.md)을 가린다. 모든 토큰에 있어야 하고, 없으면 `401`이다 |

---

## 2. backend 설정

| 환경변수 | 필수 | 기본값 | 설명 |
|----------|------|--------|------|
| `OIDC_ENABLED` | O | `true` | 인증 활성화 여부 |
| `OIDC_ISSUER_URL` | O | - | 토큰의 `iss`와 글자 하나까지 같은 값. 인증 서버의 공개 주소 뒤에 `/`를 붙인다 (예: `https://auth.example.com/`) |
| `OIDC_AUDIENCE` | O | - | 토큰의 `aud`에 있어야 하는 값. 앱 클라이언트를 등록할 때 정한 audience (예: `app-api`). 비우면 `aud`를 확인하지 않는다 |
| `OIDC_DISCOVERY_URL` | X | issuer 아래의 `.well-known/openid-configuration` | discovery 문서 주소 |
| `OIDC_JWKS_CACHE_TTL_SECONDS` | X | `3600` | discovery 문서와 공개 키의 캐시 시간 (초) |
| `OIDC_JWT_ALGORITHMS` | X | `RS256,RS384,RS512,ES256,ES384,ES512` | 받는 토큰 서명 알고리즘 (콤마 구분). `ML-DSA-44`, `ML-DSA-65`, `ML-DSA-87`도 넣을 수 있다. 비었거나 모르는 이름이 있으면 기동하지 않는다 |
| `MCP_RESOURCE` | X | - | MCP 서버의 공개 주소(resource). MCP 클라이언트가 받는 토큰의 `aud`에 이 값이 있어야 한다 (예: `https://mcp.example.com`). 비우면 MCP 서버를 쓰지 않는다 ([MCP 서버](mcp.ko.md)) |
| `MCP_READ_SCOPE` | X | `mcp:read` | MCP 경로에 필요한 scope |
| `MCP_WRITE_SCOPE` | X | `mcp:write` | MCP 경로에서 데이터를 바꾸는 요청에 더 필요한 scope |
| `MCP_VISIBILITY_SCOPE` | X | `mcp:visibility` | 공개 범위 도구(`set_visibility`)에 쓰기 scope 대신 필요한 scope |
| `HIPSTER_TIMER_AUTH_ADMIN_URL` | X | - | 인증 서버의 `/identity/` 주소 (예: `https://auth.example.com/identity/`). 비우면 admin API를 부르지 않는다 |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID` | X | - | admin API 토큰을 받는 클라이언트의 id |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET` | X | - | 그 클라이언트의 비밀 값 |
| `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE` | X | - | admin API 토큰 요청의 audience |

전체 목록은 [환경 변수](../getting-started/configuration.md)와 [프로덕션 배포](../deployment/production.ko.md)에 있습니다.

### 예시 설정 (.env)

```bash
OIDC_ENABLED=true
OIDC_ISSUER_URL=https://auth.example.com/
OIDC_AUDIENCE=app-api
HIPSTER_TIMER_AUTH_ADMIN_URL=https://auth.example.com/identity/
HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID=<admin API 클라이언트 id>
HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET=<admin API 클라이언트 비밀 값>
HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE=<admin API audience>
```

### Kratos admin API

backend는 인증 서버의 관리 API를 `HIPSTER_TIMER_AUTH_ADMIN_URL` 아래 경로(`/admin/identities…`)로 부릅니다.

| 요청 | 쓰는 곳 |
|------|---------|
| `DELETE /admin/identities/{id}/sessions` | 회원 탈퇴 신청 |
| `DELETE /admin/oauth2/auth/sessions/consent?subject={id}&all=true` | identity 삭제 전 OAuth2 승인 폐기 |
| `DELETE /admin/oauth2/auth/sessions/login?subject={id}` | identity 삭제 전 로그인 세션 폐기 |
| `DELETE /admin/identities/{id}` | 탈퇴 계정 파기, 미인증 가입 정리, 게스트 폐기 |
| `GET /admin/identities` | 미인증 가입 정리 |
| `POST /admin/identities` | 게스트 생성 |

identity를 지우기 전에 그 계정이 앱에 내준 OAuth2 승인(발급한 토큰 포함)과 로그인 세션을 위의 두 요청으로 차례로 폐기합니다. 두 요청이 모두 `204`여야 identity를 지웁니다. 인증 서버가 이 두 경로를 제공하지 않으면 계정을 지우지 못하고 남깁니다. 탈퇴 계정은 다음 파기 실행에서 다시 지웁니다.

인증 서버가 admin API를 여는 방법은 두 가지입니다([관리 API](https://onprem-hipster-timer.github.io/auth/features/admin-api/)).

| 인증 서버의 방법 | backend 설정 |
|------------------|--------------|
| 토큰으로 보호하는 관리 경로 | `HIPSTER_TIMER_AUTH_ADMIN_URL`은 공개 주소의 `/identity/`. `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID`, `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET`, `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE`를 모두 설정한다 |
| 관리 리스너 | `HIPSTER_TIMER_AUTH_ADMIN_URL`은 관리 리스너 주소의 `/identity/` (예: `http://10.0.0.5:8081/identity/`). 세 값은 비운다 |

세 값을 설정하면 backend는 admin 요청마다 `Authorization: Bearer` 토큰을 싣습니다.

- 토큰은 issuer discovery의 `token_endpoint`에서 `client_credentials` grant로 받습니다. `client_id`, `client_secret`, `audience`(`HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE`)를 요청 본문에 넣습니다(`client_secret_post`).
- 받은 토큰은 `expires_in`이 끝나기 30초 전까지 다시 씁니다.
- admin API가 `401`로 답하면 토큰을 버립니다. 다음 admin 요청이 새 토큰을 받습니다.
- 토큰을 받지 못하면 admin 요청을 보내지 않고 그 호출을 실패로 처리합니다. 게스트 생성은 `503`입니다.
- 세 값 중 하나라도 설정했으면 세 값과 `OIDC_ISSUER_URL`이 모두 있어야 backend가 기동합니다.

그 클라이언트는 인증 서버에 다음 값으로 등록합니다([클라이언트 등록](https://onprem-hipster-timer.github.io/auth/integrate/registration/)).

| 항목 | 값 |
|------|----|
| grant type | `client_credentials` |
| audience | `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE`와 같은 값 |
| token endpoint auth method | `client_secret_post` |

인증 서버의 `ADMIN_JWT_SUBJECTS`에는 그 클라이언트의 id를, `ADMIN_JWT_AUDIENCE`에는 그 audience를 넣습니다.

---

## 3. 토큰 검증

backend는 `Authorization: Bearer` 토큰을 다음 순서로 확인합니다. 하나라도 맞지 않으면 `401`입니다.

| 확인 | 조건 |
|------|------|
| 서명 | 토큰 헤더의 `kid`에 맞는 공개 키로 검증된다. 알고리즘은 `OIDC_JWT_ALGORITHMS`에 있는 것만 받는다 |
| 시각 | `exp`, `nbf`, `iat`가 맞다 |
| `iss` | `OIDC_ISSUER_URL`과 글자 하나까지 같다. 끝의 `/`도 같아야 한다 |
| `aud` | 문자열이나 배열이고 `OIDC_AUDIENCE`를 담는다 |
| `sub` | 비어 있지 않다 |
| `schema_id` | 비어 있지 않은 문자열이다 |

ML-DSA 토큰은 JWKS의 `kty`가 `AKP`인 키로 검증합니다(RFC 9964). 키의 `alg`가 토큰 헤더의 `alg`와 같아야 합니다.

`alg`나 `pub`가 없거나 `pub` 길이가 `alg`와 맞지 않는 `AKP` 키는 쓰지 않습니다. 같은 JWKS의 다른 키는 그대로 씁니다.

알고리즘 전환 순서와 토큰 크기는 [양자내성](../deployment/post-quantum.md)에 있습니다.

`schema_id`가 `KRATOS_GUEST_SCHEMA_ID`(기본 `guest`)인 토큰은 게스트 토큰입니다. 회원 경로는 게스트 토큰을 `403`으로 거절합니다([게스트 계정 가이드의 회원 경로](guest.ko.md#회원-경로)).

### 공개 키 캐시

- discovery 문서와 공개 키는 `OIDC_JWKS_CACHE_TTL_SECONDS` 동안 캐시합니다.
- 토큰의 `kid`가 캐시한 공개 키에 없으면 `jwks_uri`에서 공개 키를 한 번 다시 받습니다. 동시에 온 요청은 그 한 번을 함께 기다립니다.
- 다시 받기에 성공한 뒤 30초 동안은 모르는 `kid`가 와도 다시 받지 않고 캐시한 키로만 검증합니다(`401`).
- 다시 받기에 실패하면 캐시한 키를 그대로 두고 그 요청에 `503`으로 답합니다.
- discovery 문서나 공개 키를 처음 받지 못해도 `503`입니다.

### MCP 토큰

MCP 토큰은 `aud`에 `MCP_RESOURCE`가 있는 토큰입니다. MCP 클라이언트가 인증 서버에서 받습니다. 그 클라이언트의 audience와 scope는 인증 서버의 [클라이언트 등록](https://onprem-hipster-timer.github.io/auth/integrate/registration/)에서 정합니다.

MCP 경로는 MCP 서버의 엔드포인트 `/mcp`입니다. 도구와 메타데이터는 [MCP 서버](mcp.ko.md)에 있습니다.

MCP 토큰은 MCP 경로에서만 받습니다. 그 밖의 경로는 MCP 토큰을 `401`로 거절합니다. `aud`에 `OIDC_AUDIENCE`가 함께 있어도 같습니다.

MCP 경로는 `aud`에 `MCP_RESOURCE`가 없는 토큰을 `401`로 거절합니다. 앱의 토큰도 마찬가지입니다.

서명, 시각, `iss`, `sub`, `schema_id`는 다른 토큰과 같은 순서로 확인합니다. 게스트 토큰은 `403`입니다.

`MCP_RESOURCE`가 비어 있으면 MCP 경로는 `404`이고, 그 밖의 경로는 `MCP_RESOURCE`를 넣기 전과 같습니다.

`MCP_RESOURCE`는 `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`와 달라야 합니다. 같으면 backend가 기동하지 않습니다.

`MCP_RESOURCE`는 쿼리, fragment, 끝 `/`가 없는 http(s) 주소여야 합니다. `aud`와 글자 그대로 비교하기 때문입니다. 아니면 backend가 기동하지 않습니다.

MCP 경로의 `401`과 `403`은 `WWW-Authenticate`에 보호 리소스 메타데이터 주소(`resource_metadata`)를 담습니다. 주소는 `MCP_RESOURCE`에서 만듭니다([인증 서버를 찾는 방법](mcp.ko.md#2-인증-서버를-찾는-방법)).

#### scope

scope는 토큰에서만 읽습니다. `scp` 클레임이 문자열 배열이면 그것을 쓰고, 아니면 `scope` 클레임(공백으로 나눈 문자열, RFC 9068)을 봅니다. 둘 다 그 모양이 아니면 scope가 없는 토큰입니다.

MCP 경로는 `MCP_READ_SCOPE`가 있어야 합니다.

데이터를 바꾸는 요청은 `MCP_WRITE_SCOPE`도 있어야 합니다. 공개 범위 도구(`set_visibility`)는 그 대신 `MCP_VISIBILITY_SCOPE`가 있어야 합니다. backend는 쓰기 트랜잭션을 열기 전에 이것을 확인하고, 없으면 아무것도 바꾸지 않고 답합니다.

쓰기 도구를 부르는 요청은 도구를 실행하기 전에 읽기 scope와 그 도구의 scope를 함께 확인합니다. 둘 중 하나라도 없으면 두 scope를 한 번에 요구합니다.

scope가 모자라면 `403`과 함께 필요한 scope를 모두 `WWW-Authenticate` 헤더에 담아 답합니다(RFC 6750 3.1). 클라이언트는 이 scope로 토큰을 다시 받습니다. `error_description`과 응답 본문의 `detail`에는 없는 권한과 다시 연결하는 방법이 있습니다([MCP 서버의 권한](mcp.ko.md#4-권한)).

```http
HTTP/1.1 403 Forbidden
WWW-Authenticate: Bearer error="insufficient_scope", scope="mcp:read mcp:write", error_description="<설명>", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
```

쓰기 도구를 부르지 않는 요청에서 읽기 scope가 없으면 읽기 scope만 요구합니다.

```http
HTTP/1.1 403 Forbidden
WWW-Authenticate: Bearer error="insufficient_scope", scope="mcp:read", error_description="<설명>", resource_metadata="https://mcp.example.com/.well-known/oauth-protected-resource"
```

scope 이름은 공백, 큰따옴표, 역슬래시가 없는 출력 가능한 ASCII 문자열이어야 하고 둘이 달라야 합니다. 아니면 backend가 기동하지 않습니다.

---

## 4. 인증 모듈과 라우터

### 인증 모듈 구성 (객체 의존성과 역할)

인증 로직은 `app/core/auth/` 패키지에 책임별로 분리되어 있습니다. 하위호환을 위해
`from app.core.auth import X` 형태의 기존 import 경로는 그대로 동작합니다.

| 모듈 | 객체 | 역할 |
|------|------|------|
| `model.py` | `CurrentUser` | 검증된 JWT 클레임에서 추출한 인증 주체. **DB에 영속되지 않는 휘발성 값 객체**(영속 표시 프로필 `UserProfile`과 별개 개념). `from_claims()`(클레임→객체 단일 매핑)·`mock()`(OIDC 비활성화 시 주입) 제공. |
| `client.py` | `OIDCClient` / `oidc_client` (싱글톤) | JWT 검증 전담. discovery 문서와 `jwks_uri`의 공개 키를 TTL 캐싱하고, `verify_token()`으로 서명·표준 클레임(exp/nbf/iat)·issuer·audience를 검증. |
| `dependencies.py` | `authenticate_request` | 토큰 검증만 한다(회원·게스트 구분 없음). `AuthMiddleware`가 채운 `request.state.current_user`가 있으면 재사용하고, 없으면 `oidc_client`로 직접 검증. `get_current_user`와 게스트 의존성이 쓴다. |
| `dependencies.py` | `ensure_member` | **회원 판정**. 토큰의 `schema_id`가 게스트 schema면 `403`, `schema_id`가 비어 있지 않은 문자열이 아니면 `GUEST_ENABLED`와 상관없이 `401`(`require_schema_id`). REST·GraphQL·WebSocket의 회원 인증이 모두 거친다([게스트 계정](./guest.ko.md#회원-경로)). |
| `dependencies.py` | `get_current_user` | **인증 게이트**(실패 시 `401`). 검증한 토큰을 `ensure_member`로 넘겨 회원만 통과시킨다. `AuthMiddleware`가 채운 `request.state.current_user`가 있으면 재사용하고, 없으면 `oidc_client`로 직접 검증. |
| `dependencies.py` | `get_optional_current_user` | 선택적 인증(미인증 허용 엔드포인트용). 토큰이 없으면 `None` 반환. |
| `dependencies.py` | `get_current_user_synced` | 인증 게이트 + 최소 표시 프로필 JIT 동기화. 인증 REST 라우터 dependency 전용(아래 「인증 라우터 구성」 참고). |
| `middleware.py` | `AuthMiddleware` | 라우팅 이전 단계에서 토큰을 **best-effort로 검증**해 `request.state.current_user`를 사전 설정(거부하지 않음). 실패/무토큰이면 `None`. |
| `mcp.py` | `authenticate_mcp`, `require_mcp_scopes`, `require_mcp_write_scope` | [MCP 토큰](#mcp-토큰)의 인증. `/mcp`에서는 `authenticate_mcp`가 `AuthMiddleware`가 검증한 사용자 가운데 aud에 `MCP_RESOURCE`가 있는 사용자만 `ensure_member`로 넘기고(그 밖에는 MCP 토큰으로 다시 검증해 `401`의 종류를 가린다), `require_mcp_scopes`가 읽기 scope와 쓰기 도구의 scope를 확인한다. MCP SDK는 인증에 관여하지 않는다. `get_db_transactional`은 세션을 열기 전에 `require_mcp_write_scope`를 거쳐 MCP 도구 호출의 scope를 확인한다. 테스트는 `tests/core/test_auth_mcp.py`, `tests/mcp/`. |

??? info "CurrentUser와 UserProfile의 차이"

    | 구분 | `CurrentUser` | `UserProfile` |
    |------|---------------|---------------|
    | 성격 | 검증된 JWT에서 만든 요청 범위 인증 주체 | DB에 저장되는 표시 프로필/JIT 캐시 |
    | 생명주기 | 매 요청마다 토큰 검증 결과로 생성 | 로그인한 사용자의 클레임으로 upsert되어 유지 |
    | 정본성 | 인증·인가 판단의 현재 정본 | 친구 목록, 친구코드, 표시명, 아바타, 검증 이메일 인덱스용 보조 데이터 |
    | 대표 필드 | `sub`, `email`, `email_verified`, `name`, `picture`, `schema_id`, `raw_claims` | `sub`, `iss`, `display_name`, `avatar_url`, `friend_code`, `verified_email` |
    | 실패 영향 | 없으면 인증 실패(`401`) | 동기화 실패 시 요청은 진행하고 표시정보만 degrade |
    | 게스트 계정 | 만들어진다. 유효한 게스트 토큰이면 `schema_id`가 게스트 schema이고 `email`은 없다 | 만들어지지 않는다 |

    회원의 기본 흐름은 `JWT -> CurrentUser -> 회원 판정(ensure_member) -> UserProfile JIT 동기화 -> 도메인 서비스`입니다.
    도메인 소유권과 인가 판단은 계속 `CurrentUser.sub`를 기준으로 하고, `UserProfile`은
    다른 사용자에게 보여줄 최소 표시정보와 친구 추가용 인덱스를 제공하는 역할만 맡습니다.

    [게스트 계정](guest.ko.md)의 토큰도 `AuthMiddleware`가 검증해 `CurrentUser`로 만듭니다. 회원 경로에서는 회원 판정이
    `403`으로 거절하므로 JIT 동기화에 닿지 않고, `UserProfile` 행이 생기지 않습니다. 게스트를 받는 경로는
    `get_current_guest`가 같은 `CurrentUser`를 받아 `guest` 테이블의 행(Kratos identity id, 속한 리소스, 이름)으로
    접근을 판정합니다. 게스트 도메인이 저장하는 것은 그 행뿐입니다. 게스트를 받는 리소스는 게스트가 남긴 데이터를 따로 저장할 수 있습니다.

    | | 회원 | 게스트 |
    |---|---|---|
    | `CurrentUser` | 만들어진다 | 만들어진다 (`is_guest`가 참) |
    | 통과하는 의존성 | `get_current_user`, `get_current_user_synced` | `get_current_guest`, `require_guest_access` |
    | `UserProfile` | JIT 동기화로 upsert | 없음 |
    | backend에 저장되는 것 | `UserProfile`, `owner_id`로 격리한 데이터 | `guest` 테이블의 행 |
    | 요청 한도의 키 | `sub` (`per_ip` 규칙은 IP) | `sub` (`per_ip` 규칙은 IP) |

    확장 기준:

    - 인증·인가 판단에 필요한 클레임은 `CurrentUser` 또는 `raw_claims`에서 읽습니다.
    - `request.state.current_user`가 있다고 회원인 것은 아닙니다. 회원만 받는 코드는 `get_current_user`(또는 `ensure_member`)를 거칩니다.
    - 화면 표시, 친구 검색, 외부 공유 식별자처럼 요청 밖에서도 재사용할 값은 `UserProfile`에 저장합니다.
    - API 응답 형태가 필요하면 `CurrentUser`나 `UserProfile`을 그대로 노출하지 말고 도메인 DTO를 둡니다.

    프론트엔드에서 `GET /v1/users/me`로 본인 표시정보와 `friend_code`를 사용하는 흐름은
    [친구 추가 가이드](add-friend.ko.md)와 [Friend & Visibility API 가이드](friend.ko.md)를 참고하세요.

#### 객체 의존성

```mermaid
graph TD
    SYNC["get_current_user_synced"] --> DEP["get_current_user<br/>(dependencies.py)"]
    SYNC -->|JIT upsert| UPS["UserProfileService<br/>(domain/user)"]
    DEP -->|회원 판정| EM["ensure_member<br/>(dependencies.py)"]
    DEP --> AR["authenticate_request<br/>(dependencies.py)"]
    GG["get_current_guest<br/>(domain/guest)"] --> AR
    AR -.->|state 있으면 재사용| MW["AuthMiddleware<br/>(middleware.py)"]
    AR -->|state 없으면 직접 검증| OC["oidc_client<br/>(client.py)"]
    RL["RateLimitMiddleware"] -.->|user 키로 재사용| MW
    MW -->|verify_token| OC
    OC -->|from_claims| CU["CurrentUser<br/>(model.py)"]
```

토큰 검증은 `authenticate_request` 한 곳에서 합니다. 회원 경로(`get_current_user`)는 그 결과를 `ensure_member`로 넘기고, 게스트를 받는 경로(`get_current_guest`)는 `ensure_member`를 거치지 않고 같은 `CurrentUser`를 받습니다. `schema_id` 클레임이 없는 토큰은 두 경로 모두 `401`입니다(`require_schema_id`). 그 뒤의 의존성은 [게스트 계정 가이드의 객체 의존성](guest.ko.md#객체-의존성)에 있습니다.

#### 요청 수명주기에서의 협력

미들웨어는 `app/main.py`에서 **AuthMiddleware가 RateLimitMiddleware보다 먼저 실행**되도록 등록됩니다.

1. **AuthMiddleware** — 토큰을 best-effort 검증해 `request.state.current_user`를 채웁니다(거부하지 않음).
2. **RateLimitMiddleware** — `request.state.current_user`를 **그대로 재사용**해 사용자 단위로 레이트 리밋을 키잉합니다(중복 토큰 검증 없음). 미인증이면 IP 기반. 규칙에 `per_ip`가 있으면(게스트 이름 찾기·생성) 토큰이 있어도 IP로 셉니다.
3. **게스트 관문** (`app/middleware/guest_gate.py`) — 게스트 단계(이름 찾기·생성·자기 삭제)면 Turnstile 토큰을 확인합니다([게스트 계정 가이드](guest.ko.md#turnstile-토큰)).
4. **`get_current_user` / `get_current_user_synced`** — 엔드포인트(또는 부모 라우터) 의존성으로서 실제 `401` 게이트를 담당하며, 역시 `request.state`를 재사용합니다. 토큰이 유효해도 `ensure_member`가 게스트 토큰을 `403`으로 거절합니다.

결과적으로 토큰 검증은 사실상 1회(`AuthMiddleware`)만 수행되고, 미들웨어와 의존성이
`request.state.current_user`를 공유해 중복 검증을 피합니다. `AuthMiddleware`는 게이트가
아니므로 인증 강제는 **항상 의존성 계층**에서 일어납니다.

### 인증 라우터 구성 (게이트 + JIT 프로필 동기화)

인증이 필요한 모든 REST 경로는 개별 엔드포인트마다 `Depends`를 반복하지 않고,
**부모 라우터에 인증 의존성을 한 번만 선언**하여 보호합니다.

```python
# app/api/v1/__init__.py
authed = APIRouter(prefix="/v1", dependencies=[Depends(get_current_user_synced)])
for r in (schedules_router, timers_router, tags_router, todos_router,
          meetings_router, friends_router, users_router, visibility_router):
    authed.include_router(r)
api_router.include_router(authed)
```

부모 라우터에 선언된 `get_current_user_synced`는 두 가지 일을 합니다.

1. **토큰 검증 게이트** — `get_current_user`에 위임하여 토큰을 검증합니다. 실패 시
   `401`을 반환하며, 하위 모든 인증 REST 경로에 자동으로 적용됩니다.
2. **최소 사용자 프로필 JIT 동기화** — 인증된 사용자의 표준 OIDC 클레임으로
   `UserProfile`을 upsert합니다. 덕분에 프론트가 별도 프로필 조회를 호출하지 않아도
   활성 사용자의 표시정보(이름·아바타)와 **이메일 친추 인덱스**가 준비됩니다.

동기화는 `SAVEPOINT`(`begin_nested`) 안에서 best-effort로 수행되므로, 동기화가
실패하더라도 엔드포인트 트랜잭션을 오염시키지 않고 요청을 그대로 진행합니다
(표시정보만 `None`으로 degrade). 또한 PK 조회 후 신규이거나 값이 바뀐 경우에만
기록하여 write 증폭을 방지합니다.

!!! note "공개(무인증) 라우터"
    `holidays`, `timers_ws`(WebSocket), `graphql`, `ws_playground`, `guests`는 이 게이트 밖에
    별도로 등록됩니다. GraphQL은 컨텍스트 단계에서 인증을 처리합니다(5장 참고).
    미팅의 조회·참여·가능 시간·결과 경로(`meetings.shared_router`)도 게이트 밖에 있고, 회원 토큰이면 경로의
    의존성(`get_meeting_caller`)이 `get_current_user_synced`를 부릅니다. 게스트와 로그인하지 않은 방문자도 받습니다
    ([미팅 가이드의 접근 권한](meeting.ko.md#접근-권한)).
    `guests`(`/v1/guests/*`)는 게스트 전용 의존성을 쓰고 회원 토큰을 받지 않습니다([게스트 계정](./guest.ko.md)).

### 데이터 격리

모든 사용자 데이터는 `owner_id` 필드로 격리됩니다:
- Schedule, Todo, Tag, Timer 등 모든 모델에 `owner_id` 필드 존재
- `owner_id`는 JWT의 `sub` claim 값과 매칭
- 다른 사용자의 데이터에는 접근 불가 (404 반환)

### 기존 데이터 마이그레이션

마이그레이션 시 기존 데이터에 할당할 `owner_id`를 환경변수로 지정할 수 있습니다:

```bash
# 개발환경 (기본값: test-user-id)
# OIDC_ENABLED=false 시 mock 사용자와 일치하여 기존 데이터에 접근 가능
alembic upgrade head

# 프로덕션 (특정 사용자 ID 지정)
MIGRATION_DEFAULT_OWNER_ID=admin-user-oidc-sub alembic upgrade head
```

| 환경 | MIGRATION_DEFAULT_OWNER_ID | 설명 |
|------|---------------------------|------|
| 개발 | `test-user-id` (기본값) | Mock 사용자와 일치 |
| 프로덕션 | 실제 OIDC sub | 관리자 또는 기존 사용자의 sub claim |


---

## 5. 프론트엔드 통합 가이드

### 인증 헤더 형식

모든 API 요청에 Bearer 토큰을 포함해야 합니다:

```
Authorization: Bearer <access_token>
```

### REST API 요청 예시

#### JavaScript (fetch)

```javascript
const accessToken = 'your-access-token';

const response = await fetch('http://localhost:2614/v1/schedules', {
  method: 'GET',
  headers: {
    'Authorization': `Bearer ${accessToken}`,
    'Content-Type': 'application/json',
  },
});

if (response.status === 401) {
  // 토큰 만료 또는 유효하지 않음 → 재로그인 필요
  redirectToLogin();
}

const data = await response.json();
```

#### Axios 인터셉터

```javascript
import axios from 'axios';

const api = axios.create({
  baseURL: 'http://localhost:2614/v1',
});

// 요청 인터셉터: 토큰 자동 추가
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('access_token');
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

// 응답 인터셉터: 401 처리
api.interceptors.response.use(
  (response) => response,
  (error) => {
    if (error.response?.status === 401) {
      // 토큰 갱신 또는 재로그인
      handleTokenRefresh();
    }
    return Promise.reject(error);
  }
);
```

### GraphQL 요청 예시

```javascript
const query = `
  query GetCalendar($startDate: Date!, $endDate: Date!) {
    calendar(startDate: $startDate, endDate: $endDate) {
      days {
        date
        events {
          id
          title
        }
      }
    }
  }
`;

const response = await fetch('http://localhost:2614/v1/graphql', {
  method: 'POST',
  headers: {
    'Authorization': `Bearer ${accessToken}`,
    'Content-Type': 'application/json',
  },
  body: JSON.stringify({
    query,
    variables: {
      startDate: '2026-01-01',
      endDate: '2026-01-31',
    },
  }),
});
```

### 에러 응답 처리

#### 401 Unauthorized

```json
{
  "detail": "Authorization header missing"
}
```
또는
```json
{
  "detail": "Invalid token: Signature verification failed"
}
```

**처리 방법**: 
1. 리프레시 토큰으로 액세스 토큰을 갱신한다 ([토큰 갱신](https://onprem-hipster-timer.github.io/auth/integrate/client/#5-토큰-갱신))
2. 갱신이 실패하면 다시 로그인한다

`schema_id` 클레임이 없거나 비어 있지 않은 문자열이 아닌 토큰도 `401`입니다. 게스트 계정을 켰는지와 상관없습니다.

```json
{
  "detail": "Token missing 'schema_id' claim"
}
```

#### 403 Forbidden (게스트 토큰)

게스트 계정의 토큰으로 회원 경로를 부르면 `GUEST_ENABLED`와 상관없이 `403`입니다. WebSocket은 `1008`로 닫습니다.

```json
{
  "detail": "Guest accounts cannot use this endpoint"
}
```

#### 403 Forbidden (GraphQL)

GraphQL에서 인증 없이 보호된 쿼리 실행 시:

```json
{
  "data": null,
  "errors": [
    {
      "message": "인증이 필요합니다. Authorization 헤더에 Bearer 토큰을 제공해주세요."
    }
  ]
}
```

#### 503 Service Unavailable

backend가 issuer의 discovery 문서나 공개 키를 받지 못했습니다([공개 키 캐시](#공개-키-캐시)). 같은 토큰으로 잠시 뒤 다시 보냅니다.

```json
{
  "detail": "Authentication service unavailable"
}
```

### 토큰 받기와 갱신

토큰은 앱이 인증 서버에서 직접 받고 갱신합니다. 순서는 [클라이언트 앱](https://onprem-hipster-timer.github.io/auth/integrate/client/)에 있습니다. 인가 요청의 `audience`에는 backend의 `OIDC_AUDIENCE`를 넣습니다.


---

## 6. 개발 환경의 인증 비활성화

로컬 개발이나 테스트에서는 인증 서버 없이 backend만 띄울 수 있습니다. `OIDC_ENABLED=false`면 토큰을 검증하지 않고 고정된 사용자로 처리합니다.

### 방법 1: 환경변수 설정

```bash
# .env 파일
OIDC_ENABLED=false
```

### 방법 2: 환경변수 직접 지정

=== "Linux/Mac"
    ```bash
    OIDC_ENABLED=false uvicorn app.main:app --reload
    ```

=== "Windows (PowerShell)"
    ```powershell
    $env:OIDC_ENABLED="false"; uvicorn app.main:app --reload
    ```

### 인증 비활성화 시 동작

인증이 비활성화되면 모든 요청에 아래의 **Mock 사용자**가 자동으로 주입됩니다:

```json
{
  "sub": "test-user-id",
  "email": "test@example.com",
  "name": "Test User"
}
```

!!! warning "주의"
    프로덕션 환경에서는 반드시 `OIDC_ENABLED=true`로 설정하세요!

### 테스트 환경

pytest 실행 시 자동으로 인증이 비활성화됩니다 (`tests/conftest.py`에서 설정):

```python
import os
os.environ["OIDC_ENABLED"] = "false"
```


---

## 7. 다른 OIDC Provider

backend는 discovery와 `jwks_uri`를 제공하는 다른 OIDC Provider의 토큰도 검증합니다. 그 Provider는 모든 토큰에 `schema_id` 클레임(게스트 schema id가 아닌 값)을 넣어야 합니다. 없으면 `401`입니다.

아래 기능은 인증 서버의 관리 API를 씁니다. `HIPSTER_TIMER_AUTH_ADMIN_URL`이 없으면 동작하지 않습니다.

| 기능 | admin API 없이 |
|------|----------------|
| 회원 탈퇴의 세션 만료·계정 삭제 | backend 데이터만 파기하고, 계정 삭제는 `HIPSTER_TIMER_AUTH_ADMIN_URL`을 설정할 때까지 남는다 |
| 미인증 가입 정리 | 하지 않는다 |
| [게스트 계정](guest.ko.md) | `GUEST_ENABLED=true`면 backend가 기동하지 않는다 |


---

## 관련 코드 참조

| 파일 | 설명 |
|------|------|
| `app/core/auth/` | 인증 패키지 (model·client·dependencies·middleware) |
| `app/core/auth/model.py` | `CurrentUser` 인증 주체 값 객체 |
| `app/core/auth/client.py` | `OIDCClient` / `oidc_client` (discovery·JWKS·토큰 검증) |
| `app/core/auth/dependencies.py` | `get_current_user` / `get_current_user_synced` 의존성, `ensure_member` |
| `app/domain/guest/dependencies.py` | 게스트를 받는 경로의 의존성 (`get_current_guest`, `require_guest_access`) |
| `app/core/auth/middleware.py` | `AuthMiddleware` (request.state 사전 설정) |
| `app/core/auth/mcp.py` | `/mcp`의 MCP 토큰 인증과 scope 확인 |
| `app/mcp/` | MCP 서버의 경로와 도구 ([MCP 서버](mcp.ko.md)) |
| `app/core/kratos_admin.py` | Kratos admin API 호출과 admin API 토큰 |
| `app/api/v1/__init__.py` | 인증·공개 라우터 구성 (게이트 + JIT 동기화 선언) |
| `app/core/config.py` | 환경변수 설정 |
| `app/api/v1/graphql.py` | GraphQL 컨텍스트 인증 처리 |

### CurrentUser 모델

```python
class CurrentUser(BaseModel):
    sub: str                      # 사용자 고유 식별자 (owner_id로 사용)
    email: str | None = None
    email_verified: bool = False  # 이메일 기반 친추 인덱싱 조건 (OIDC email_verified)
    name: str | None = None
    picture: str | None = None    # avatar_url 출처 (OIDC picture)
    schema_id: str | None = None  # Kratos identity schema id. 게스트 구분에 쓴다 (is_guest)
    raw_claims: dict = {}         # 전체 JWT 클레임 (필요시 확장용)
```

### FastAPI Dependency 사용법

```python
from app.core.auth import CurrentUser, get_current_user

@router.get("/protected")
async def protected_endpoint(
    current_user: CurrentUser = Depends(get_current_user),
):
    return {"user_id": current_user.sub}
```

---

## FAQ

### Q: 인증 없이 빠르게 테스트하고 싶어요

`.env` 파일에 `OIDC_ENABLED=false` 추가 후 서버 재시작

### Q: 다른 사용자의 데이터가 보이지 않아요

정상입니다. 모든 데이터는 `owner_id`로 격리되어 있습니다.

### Q: 토큰 만료 시간은 어떻게 되나요?

인증 서버 설정에 따릅니다([유효 시간](https://onprem-hipster-timer.github.io/auth/features/clients/#유효-시간)).

### Q: 인증 서버의 서명 키를 바꾸면 어떻게 되나요?

새 키로 서명한 토큰이 오면 backend가 공개 키를 다시 받습니다([공개 키 캐시](#공개-키-캐시)). 공개 키 묶음에서 뺀 키는 캐시 TTL(기본 1시간)이 지날 때까지 검증에 쓰입니다.
