# 게스트 계정 설정 (Kratos)

이 backend를 배포하고 Kratos를 직접 운영하는 조직이 게스트 계정을 켜는 데 필요한 설정 전체입니다. Ory Kratos v26.2.0에서 확인한 설정입니다. 게스트가 무엇이고 API와 요청 흐름이 어떻게 생겼는지는 [게스트 계정 가이드](../guides/guest.ko.md)에 있습니다.

게스트를 켜려면 아래 네 쪽을 모두 갖춥니다. Kratos와 backend 중 한쪽만 바꾸면 게스트 생성·로그인이 실패하거나, 모든 회원 토큰이 `401`이 됩니다.

| 어디 | 무엇 |
|------|------|
| backend | 환경 변수 `GUEST_ENABLED`, `KRATOS_HOOK_JWT_AUDIENCE`, `KRATOS_HOOK_JWT_SUBJECTS`, `KRATOS_ADMIN_URL`, `KRATOS_PUBLIC_URL`, `TURNSTILE_SECRET_KEY` |
| Kratos | 게스트 identity schema, JWT 클레임 매퍼의 `schema_id`, 로그인 훅, 설정 훅, backend가 닿는 admin API |
| 인증 서버 | 훅 요청에 싣는 액세스 토큰. 회원 토큰과 같은 발급자가 발급한다 (1.3) |
| Cloudflare Turnstile | 위젯(사이트 키는 클라이언트, 비밀 키는 backend). 게스트를 켜면 반드시 쓴다 |

게스트를 켜도 회원 로그인의 Kratos 판정은 그대로입니다. Kratos가 훅으로 backend에 묻는 것은 게스트의 로그인과 설정 변경뿐입니다. 로그인·설정 요청 자체는 회원과 게스트 모두 backend의 `/auth` 프록시를 지납니다.

게스트를 받는 리소스는 미팅입니다. 아래 설정을 마치면 게스트 허용(`allow_guests`)을 켠 `public` 미팅에서 게스트를 만들 수 있고, 그 밖의 미팅에서는 게스트 이름 찾기와 생성이 `403`입니다([미팅 가이드의 게스트 계정](../guides/meeting.ko.md#게스트-계정)).

## 1. backend 환경 변수

| 변수 | 값 | 설명 |
|------|----|------|
| `GUEST_ENABLED` | `true` | 게스트 기능을 켠다. 기본 `false` |
| `KRATOS_HOOK_JWT_AUDIENCE` | 예: `kratos-hooks` | 훅 토큰의 `aud`에 있어야 하는 값. `OIDC_AUDIENCE`와 달라야 한다 (1.3) |
| `KRATOS_HOOK_JWT_SUBJECTS` | 훅 호출용 클라이언트의 id | 훅 토큰의 `sub`로 받는 값. 여럿이면 콤마로 나눈다 (1.3) |
| `KRATOS_ADMIN_URL` | 예: `http://127.0.0.1:4434` | backend가 게스트 identity를 만들고 지운다 |
| `KRATOS_PUBLIC_URL` | 예: `http://127.0.0.1:4433` | `/auth` 프록시가 넘기는 곳. 게스트도 회원처럼 `/auth`로 로그인하고 JWT를 받는다 |
| `TURNSTILE_SECRET_KEY` | Turnstile 위젯의 비밀 키 | 게스트 단계 요청의 `X-Turnstile-Token` 토큰을 확인한다 (1.1) |
| `TURNSTILE_VERIFY_URL` | 기본 `https://challenges.cloudflare.com/turnstile/v0/siteverify` | 토큰 확인 주소. 보통 바꾸지 않는다 |
| `KRATOS_GUEST_SCHEMA_ID` | `guest` (기본값) | Kratos의 게스트 identity schema id. 바꾸면 아래 Kratos 설정의 `'guest'`도 모두 바꾼다 |

`GUEST_ENABLED=true`인데 `KRATOS_PUBLIC_URL`, `KRATOS_ADMIN_URL`, `KRATOS_HOOK_JWT_AUDIENCE`, `KRATOS_HOOK_JWT_SUBJECTS`, `KRATOS_GUEST_SCHEMA_ID`, `TURNSTILE_SECRET_KEY`, `OIDC_ISSUER_URL`, `OIDC_AUDIENCE` 중 하나라도 비어 있으면 backend가 기동하지 않습니다.

`KRATOS_HOOK_JWT_AUDIENCE`가 `OIDC_AUDIENCE`와 같아도 backend가 기동하지 않습니다.

```bash
GUEST_ENABLED=true
KRATOS_HOOK_JWT_AUDIENCE=kratos-hooks
KRATOS_HOOK_JWT_SUBJECTS=<훅 호출용 클라이언트의 id>
KRATOS_PUBLIC_URL=http://127.0.0.1:4433
KRATOS_ADMIN_URL=http://127.0.0.1:4434
TURNSTILE_SECRET_KEY=<Turnstile 비밀 키>
```

backend는 `GUEST_ENABLED`와 상관없이 `schema_id` 클레임이 없는 토큰을 `401`로 거부합니다. Kratos의 클레임 매퍼(2.3)가 `schema_id`를 넣지 않는 배포에서는 매퍼를 먼저 바꾸고, 바꾼 매퍼로 발급한 토큰이 퍼진 뒤(tokenizer `ttl`, 기본 10분) 이 backend를 배포합니다. 순서가 바뀌면 그동안 모든 회원 토큰이 `401`입니다.

### 1.1 Cloudflare Turnstile

게스트 단계(이름 찾기 `POST /v1/guests/lookup`, 생성 `POST /v1/guests`, 자기 삭제 `DELETE /v1/guests/me`, 게스트 handle의 로그인 제출, 게스트 세션의 설정 제출)는 Cloudflare Turnstile 토큰을 요구합니다([Turnstile 토큰](../guides/guest.ko.md#turnstile-토큰)). 게스트를 켠 채 Turnstile을 끄는 설정은 없습니다.

1. Cloudflare 대시보드의 Turnstile에서 위젯을 만들고, 호스트 이름에 게스트 화면을 띄우는 클라이언트의 도메인을 넣는다. 사이트 키와 비밀 키가 나온다.
2. 사이트 키는 클라이언트에 넣는다. 클라이언트는 단계마다 위젯에서 새 토큰을 받아 `X-Turnstile-Token` 헤더로 보낸다.
3. 비밀 키는 backend의 `TURNSTILE_SECRET_KEY`에 넣는다.

- backend는 요청마다 `TURNSTILE_VERIFY_URL`에 비밀 키와 토큰만 보냅니다(접속 주소는 보내지 않는다). backend에서 `challenges.cloudflare.com`으로 나가는 HTTPS가 열려 있어야 합니다.
- 토큰은 위젯이 준 뒤 5분 동안 유효하고 한 번만 받습니다. backend는 받은 토큰을 프로세스 메모리에 기록해 두고, 같은 토큰이 다시 오면 siteverify를 부르지 않고 `403`으로 거절합니다. `403`이면 클라이언트는 새 토큰을 받아 다시 보냅니다.
- 회원 로그인은 토큰을 요구하지 않습니다. 로그인 제출의 `identifier`가 게스트 handle(`@guest.invalid`)일 때만 토큰을 확인합니다.
- 로그인 토큰은 제출마다 확인합니다. 비밀번호가 틀리면 클라이언트는 새 토큰을 받아 다시 보냅니다.
- `CORS_ALLOW_HEADERS`를 `*`가 아닌 목록으로 정했다면 `X-Turnstile-Token`을 넣습니다.
- 개발·테스트용 비밀 키(Cloudflare 문서의 테스트 키): `1x0000000000000000000000000000000AA`는 어떤 토큰이든 통과시키고, `2x0000000000000000000000000000000AA`는 모두 거절하고, `3x0000000000000000000000000000000AA`는 이미 쓴 토큰으로 답합니다. 테스트 키의 위젯은 늘 같은 더미 토큰을 주므로, 이 세 키로는 backend가 토큰을 기록하지 않습니다. 운영에 쓰지 않습니다.

### 1.2 접속 주소와 요청 한도

게스트 이름 찾기와 생성은 각각 IP당 분당 100회, `/auth` 제출은 IP당 분당 60회로 제한하고, 로그인 제출은 같은 IP에서 같은 식별자로 분당 5회까지 받습니다. 이 한도는 backend가 방문자의 주소를 바르게 알 때만 지켜집니다.

- backend 앞에 프록시가 있으면 프록시가 `X-Forwarded-For`를 방문자 주소로 덮어쓰고, backend는 그 프록시의 요청만 받아야 합니다(`ORIGIN_VERIFY_HEADER`·`ORIGIN_VERIFY_SECRET`, 또는 `TRUSTED_PROXY_IPS`·`PROXY_FORCE`). 설정은 [환경 변수](../getting-started/configuration.ko.md)와 [레이트 리밋](../development/rate-limit.ko.md)에 있습니다.
- uvicorn의 `FORWARDED_ALLOW_IPS`를 `*`로 두면서 프록시를 거치지 않은 요청도 받으면, 요청이 적어 넣은 `X-Forwarded-For`가 그대로 방문자 주소가 됩니다.
- `/internal/kratos/hooks/*`는 인증 서버의 Kratos가 backend의 공개 주소로 부릅니다. 앞단 프록시는 이 경로와 `Authorization` 헤더를 그대로 backend에 넘깁니다.
- `ORIGIN_VERIFY_HEADER`·`ORIGIN_VERIFY_SECRET`을 설정하면 backend는 `/health` 밖의 모든 요청에 그 헤더를 요구합니다. 훅 요청도 같습니다.
- 앞단 프록시가 모든 요청에 출처 헤더를 붙이면, 앞단을 거친 훅 요청은 출처 확인을 통과합니다.
- 앞단을 거치지 않고 backend에 바로 온 훅 요청에 출처 헤더가 없으면 backend가 `403`으로 답하고, Kratos는 게스트의 로그인과 설정 변경을 거절합니다(회원은 영향이 없다). 이런 배치에서는 `web_hook`의 `headers`에 그 헤더를 넣습니다(2.4).
- 요청 한도와 `PROXY_FORCE`는 `/internal/kratos/hooks/*`에 적용되지 않습니다. backend의 요청 한도는 `/v1`과 `/auth` 제출만 세고, `PROXY_FORCE`는 요청 한도가 방문자 주소를 구할 때만 확인합니다.
- Kratos 공개 API와 admin API는 backend만 닿는 주소에 둡니다. 공개 API에 backend를 거치지 않고 닿을 수 있으면 `/auth` 프록시의 확인(요청 한도, 게스트 로그인·설정 제출의 Turnstile 등)이 적용되지 않습니다([`/auth` 프록시](../guides/auth-proxy.ko.md#kratos-공개-api를-backend-뒤에-두기)).

### 1.3 훅 호출 확인

Kratos의 훅 요청은 `Authorization: Bearer <JWT>`를 싣습니다. 토큰은 회원 토큰을 발급하는 인증 서버가 훅 호출용 클라이언트에 발급한 액세스 토큰입니다. 훅 요청에 토큰을 싣는 설정은 인증 서버 문서를 따릅니다.

backend는 회원 토큰과 같은 발급자(`OIDC_ISSUER_URL`)와 서명 키(`OIDC_JWKS` 또는 discovery)로 훅 토큰을 검증합니다.

훅 토큰의 `aud`에는 `KRATOS_HOOK_JWT_AUDIENCE`가 있어야 하고, `sub`는 `KRATOS_HOOK_JWT_SUBJECTS`의 값 중 하나여야 합니다.

`KRATOS_HOOK_JWT_AUDIENCE`는 `OIDC_AUDIENCE`와 다른 값입니다. 그래서 훅 토큰으로는 `/v1`에서 로그인한 사용자가 되지 않고, 회원·게스트의 토큰은 훅 경로에서 `403`입니다.

인증 서버는 훅 토큰의 `aud`에 `OIDC_AUDIENCE`를 함께 넣지 않습니다. 함께 넣은 토큰은 회원 경로에서도 검증을 통과합니다.

| 요청 | 응답 |
|------|------|
| `GUEST_ENABLED=false` | `404` (토큰을 보지 않는다) |
| 토큰이 없다 (`X-Kratos-Hook-Key`만 있는 요청도 같다) | `401` |
| 서명, 발급자, 만료 시각이 맞지 않다 | `401` |
| `aud`에 `KRATOS_HOOK_JWT_AUDIENCE`가 없거나, `sub`가 `KRATOS_HOOK_JWT_SUBJECTS`에 없다 | `403` |
| backend가 discovery나 JWKS 주소에 닿지 않는다 (`OIDC_JWKS`를 쓰지 않는 배포) | `503` |
| 토큰이 맞다 | 훅 판정. 허용은 `200` `{}`, 거절은 `403`과 Kratos 메시지(`messages`) |

토큰 확인의 `401`·`403` 응답 본문에는 `messages`가 없습니다.

## 2. Kratos 설정

`kratos serve`는 `-c`를 여러 번 받고, 뒤 파일의 값으로 앞 파일의 값을 덮습니다. 목록 값(`identity.schemas`, 훅 목록)은 합쳐지지 않고 통째로 바뀌므로, 기존 목록의 항목도 다시 적습니다. 저장소의 `dev/kratos/kratos.guest.yml`이 이 방식의 예입니다.

```bash
kratos serve -c kratos.yml -c kratos.guest.yml
```

### 2.1 게스트 identity schema

게스트의 trait은 로그인 식별자 `handle`과 이름 `name`뿐입니다. 파일: `dev/kratos/guest.schema.json`

```json
{
  "$id": "https://kratos.invalid/identity.guest.schema.json",
  "$schema": "http://json-schema.org/draft-07/schema#",
  "title": "Guest",
  "type": "object",
  "properties": {
    "traits": {
      "type": "object",
      "properties": {
        "handle": {
          "type": "string",
          "title": "Handle",
          "format": "email",
          "maxLength": 64,
          "ory.sh/kratos": {
            "credentials": {
              "password": {
                "identifier": true
              }
            },
            "verification": {
              "via": "email"
            }
          }
        },
        "name": {
          "type": "string",
          "title": "Name",
          "minLength": 1,
          "maxLength": 50
        }
      },
      "required": [
        "handle",
        "name"
      ],
      "additionalProperties": false
    }
  }
}
```

- `handle`: 비밀번호 로그인 식별자. backend가 `<guest_id>@guest.invalid`(`guest_id`는 `guest` 테이블의 행 id)로 만들고 같은 값을 인증된 주소(`verifiable_addresses`, `verified: true`)로 넣는다. 그래서 게스트도 로그인 훅 뒤의 `require_verified_address`를 통과한다. `.invalid`는 예약된 최상위 도메인이라 이 주소로 메일이 가지 않는다. 게스트는 handle을 입력하지 않는다
- `handle`의 `verification`: `require_verified_address`가 보는 인증 주소가 되려면 필요하다. `recovery`는 두지 않아 비밀번호 찾기가 없다
- `name`: 표시 이름. backend의 이름 규칙(1~50자)과 같은 길이 제한. backend는 같은 이름을 `guest.name`에도 두고 이름 찾기와 중복 검사에 쓴다
- backend의 `/auth` 프록시는 `@guest.invalid` 주소로 온 인증·복구 제출을 Kratos에 넘기지 않는다(`400 address_not_accepted`). Kratos 공개 API에 직접 온 인증 코드 요청은 Kratos가 그 주소로 메일을 큐에 넣고 주소의 `status`를 `sent`로 바꾼다. `verified`는 그대로라 로그인에는 영향이 없고, 메일은 `.invalid` 주소라 전달되지 않는다. 복구 요청은 메일을 큐에 넣지 않는다

### 2.2 identity schema 등록

```yaml
identity:
  default_schema_id: default
  schemas:
    - id: default
      url: file:///etc/config/kratos/identity.schema.json
    - id: guest
      url: file:///etc/config/kratos/guest.schema.json
```

- `default_schema_id`는 회원 schema 그대로 둔다. 셀프 가입은 기본 schema로만 되므로 아무도 게스트로 가입할 수 없다
- 게스트 identity는 backend가 admin API로만 만든다. admin API로 만들 때는 Kratos 비밀번호 정책이 적용되지 않는다

### 2.3 JWT 클레임 매퍼에 `schema_id`

세션을 JWT로 바꾸는 tokenizer 템플릿의 클레임 매퍼가 `schema_id`를 넣어야 합니다. 게스트에게는 `email` trait이 없으므로 매퍼가 `email`을 전제하면 안 됩니다. `email`은 `traits.email`에서만 읽으므로 게스트 handle(인증된 주소)은 `email` 클레임이 되지 않고, 게스트의 `email_verified`는 `false`입니다. 파일: `dev/kratos/api-jwt.claims.jsonnet`

```jsonnet
local session = std.extVar('session');
local identity = session.identity;
local traits = identity.traits;
local email = if 'email' in traits then traits.email else null;
local addresses = if 'verifiable_addresses' in identity then identity.verifiable_addresses else [];
local verified = [
  a
  for a in addresses
  if a.via == 'email' && a.verified && email != null && std.asciiLower(a.value) == std.asciiLower(email)
];

{
  claims: {
    aud: 'https://api.example.com',
    schema_id: identity.schema_id,
    [if email != null then 'email' else null]: email,
    email_verified: std.length(verified) > 0,
    [if 'name' in traits then 'name' else null]: traits.name,
  },
}
```

- `schema_id`: backend는 이 값이 `KRATOS_GUEST_SCHEMA_ID`와 같으면 게스트로 보고 회원 경로에서 `403`, 클레임이 없거나 비어 있지 않은 문자열이 아니면 `GUEST_ENABLED`와 상관없이 `401`로 거부한다
- `aud`: backend `OIDC_AUDIENCE`와 같은 값

### 2.4 로그인 훅

`selfservice.flows.login.after.password.hooks`에서 기존 `require_verified_address` 앞에 게스트 `web_hook`을 둡니다.

```yaml
selfservice:
  flows:
    login:
      after:
        password:
          hooks:
            - hook: web_hook
              config:
                url: https://api.example.com/internal/kratos/hooks/login
                method: POST
                body: file:///etc/config/kratos/hook.login.jsonnet
                response:
                  parse: true
                # Authorization: Bearer <훅 토큰>은 인증 서버가 싣는다 (1.3)
                # 앞단을 거치지 않고 backend에 바로 닿고, backend가 ORIGIN_VERIFY_HEADER를 쓰는 배포에서만 넣는다
                # headers:
                #   X-Origin-Verify: <ORIGIN_VERIFY_SECRET과 같은 값>
            - hook: require_verified_address
```

훅 본문 (`dev/kratos/hook.login.jsonnet`):

```jsonnet
function(ctx)
  if ctx.identity.schema_id != 'guest' then error 'cancel' else {
    identity_id: ctx.identity.id,
    schema_id: ctx.identity.schema_id,
  }
```

- `error 'cancel'`: 게스트가 아닌 identity는 훅을 부르지 않는다. 회원 로그인은 `require_verified_address`가 지금과 같이 판정한다(미인증 회원은 `session_verified_address_required`와 `continue_with`의 인증 플로우)
- backend는 게스트 행이 있고 리소스가 `OPEN`일 때만 게스트 로그인을 허용한다. 게스트가 아닌 요청이 오면 허용한다
- `require_verified_address`: 순서대로 실행되므로 게스트 훅 뒤에 둔다. 게스트는 handle이 인증된 주소라 통과한다
- `url`: 인증 서버의 Kratos에서 닿는 backend 주소(위 예는 backend의 공개 주소). backend는 `/internal/kratos/hooks/login`에서 받는다
- `response.parse: true`: backend의 `403` 응답이 로그인을 멈춘다. 이 값이 없으면 거절이 무시된다
- `Authorization`: 인증 서버가 훅 토큰을 싣는다. 토큰이 없거나 맞지 않으면 backend가 `401`·`403`으로 답하고(1.3), Kratos는 그 로그인을 거절한다
- `headers`: 훅 요청이 앞단 프록시를 거치지 않고 출처 확인(`ORIGIN_VERIFY_HEADER`·`ORIGIN_VERIFY_SECRET`)을 쓰는 backend에 바로 닿을 때 싣는 헤더다. 이름은 `ORIGIN_VERIFY_HEADER`의 값, 값은 `ORIGIN_VERIFY_SECRET`이다. 없으면 backend가 훅 요청을 `403`으로 거절한다(1.2). 앞단을 거치거나 출처 확인을 쓰지 않으면 넣지 않는다
- `'guest'`: `KRATOS_GUEST_SCHEMA_ID`와 같은 값

### 2.5 설정 훅

`selfservice.flows.settings.after`의 `profile`, `password`, `oidc`에 `web_hook`을 겁니다. 이 훅은 Kratos가 바뀐 identity를 저장하기 전에 실행되어 변경을 거절할 수 있습니다. 훅이 없으면 게스트가 로그인 식별자를 바꾸고, 비밀번호를 바꾸고, 소셜 로그인을 연결할 수 있습니다(Kratos는 schema와 상관없이 소셜 로그인 연결을 보여 준다).

```yaml
selfservice:
  flows:
    settings:
      after:
        profile:
          hooks:
            - hook: web_hook
              config:
                url: https://api.example.com/internal/kratos/hooks/settings/profile
                method: POST
                body: file:///etc/config/kratos/hook.settings.jsonnet
                response:
                  parse: true
        password:
          hooks:
            - hook: web_hook
              config:
                url: https://api.example.com/internal/kratos/hooks/settings/password
                method: POST
                body: file:///etc/config/kratos/hook.settings.jsonnet
                response:
                  parse: true
            - hook: revoke_active_sessions # 기존 훅을 그대로 둔다
        oidc:
          hooks:
            - hook: web_hook
              config:
                url: https://api.example.com/internal/kratos/hooks/settings/oidc
                method: POST
                body: file:///etc/config/kratos/hook.settings.jsonnet
                response:
                  parse: true
```

훅 본문 (`dev/kratos/hook.settings.jsonnet`):

```jsonnet
function(ctx)
  if ctx.identity.schema_id != 'guest' then error 'cancel' else {
    identity_id: ctx.identity.id,
    schema_id: ctx.identity.schema_id,
    traits: ctx.identity.traits,
  }
```

- URL의 마지막 경로(`profile`, `password`, `oidc`)로 backend가 어떤 변경인지 안다
- `error 'cancel'`: 게스트가 아닌 identity의 설정 변경은 훅을 부르지 않는다. 회원 설정은 backend 상태와 상관없다
- backend는 게스트의 `profile` 변경 중 `handle`이 그대로이고 이름이 [정규형](../guides/guest.ko.md#이름과-비밀번호-규칙)이며 같은 리소스의 다른 게스트가 쓰지 않는 것만 허용하고, `password`·`oidc` 변경은 거절한다
- 이름이 바뀌는 변경을 허용할 때 backend는 `guest.name`을 먼저 바꾼다. 이름 중복은 `guest` 테이블의 UNIQUE 제약이 막는다. 훅 판정은 Kratos를 부르지 않는다
- 기존 `password` 훅(`revoke_active_sessions` 등)은 목록에 다시 적는다
- 세 훅 모두 2.4와 같이 인증 서버가 훅 토큰을 싣는다. `headers`가 필요한 배치도 2.4와 같다

### 2.6 admin API

backend가 `KRATOS_ADMIN_URL`로 admin API에 닿아야 합니다. backend가 쓰는 호출은 다음과 같습니다.

| 호출 | 용도 |
|------|------|
| `POST /admin/identities` | 게스트 identity 만들기 (`schema_id`, `traits`, 비밀번호, handle을 인증된 주소로) |
| `DELETE /admin/identities/{id}` | 게스트 폐기 |

admin API는 backend 밖으로 열지 않습니다.

## 3. 게스트를 끈 상태

`GUEST_ENABLED=false`(기본)이면:

- `/v1/guests/*`와 `/internal/kratos/hooks/*`는 `404`입니다
- `schema_id`가 게스트 schema인 토큰은 모든 경로에서 거부됩니다(`403`)
- `schema_id` 클레임이 없는 토큰은 켜져 있을 때와 같이 `401`입니다
- 게스트 훅 설정을 남긴 채 backend만 끄면 게스트 로그인은 훅이 `404`를 받아 거절되고, 회원 로그인은 영향이 없습니다

게스트를 켰다가 끌 때:

- 게스트 행과 Kratos의 게스트 identity는 자동으로 지워지지 않습니다. `guest` 테이블의 `identity_id`로 Kratos admin API에서 identity를 지우고 행을 지웁니다.
- 클레임 매퍼의 `schema_id`는 게스트를 꺼도 그대로 둡니다. backend는 `schema_id`가 없는 토큰을 모두 `401`로 거부하고, 게스트 schema의 토큰은 `GUEST_ENABLED`와 상관없이 회원 경로에서 `403`입니다.

## 4. 설정 후 확인

`API`는 backend 주소, `KRATOS_PUBLIC`은 Kratos 공개 API 주소, `HOOK_JWT`는 인증 서버에서 훅 호출용 클라이언트로 받은 토큰입니다. 4.3은 게스트를 받는 미팅이 하나 있어야 합니다. 회원으로 미팅을 만들고 공개 범위를 `public`으로 정한 뒤 `allow_guests`를 켜고, `RESOURCE_TYPE`은 `meeting`, `RESOURCE_ID`는 그 미팅 id로 둡니다([미팅 가이드의 게스트 계정](../guides/meeting.ko.md#게스트-계정)). JSON은 `python3`로 읽습니다. backend가 출처 확인을 쓰고 `API`가 앞단 프록시를 거치지 않는 주소면, backend로 보내는 `curl`마다 `-H "<ORIGIN_VERIFY_HEADER의 값>: <ORIGIN_VERIFY_SECRET>"`을 더합니다(없으면 `403`).

### 4.1 Kratos가 게스트 schema를 안다

```bash
curl -s "$KRATOS_PUBLIC/schemas" | python3 -c 'import json,sys; print(*[s["id"] for s in json.load(sys.stdin)])'
# default guest
```

### 4.2 훅 엔드포인트와 토큰

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$API/internal/kratos/hooks/login" \
  -H 'content-type: application/json' -d '{"identity_id":"x","schema_id":"default"}'
# 401 (토큰 없음). 404면 GUEST_ENABLED가 꺼져 있다

curl -s -w ' %{http_code}\n' -X POST "$API/internal/kratos/hooks/login" -H "Authorization: Bearer $HOOK_JWT" \
  -H 'content-type: application/json' -d '{"identity_id":"x","schema_id":"default"}'
# {} 200
# 403이면 토큰의 aud나 sub가 KRATOS_HOOK_JWT_AUDIENCE·KRATOS_HOOK_JWT_SUBJECTS와 다르다
```

### 4.3 생성, 로그인, JWT

`TS_TOKEN1`~`TS_TOKEN4`는 Turnstile 위젯에서 받은 서로 다른 토큰입니다(이름 찾기, 생성, 로그인, 자기 삭제). backend가 테스트용 비밀 키(1.1)를 쓰는 환경에서는 아무 문자열이나 되고, 같은 값을 다시 써도 됩니다.

```bash
R="\"resource_type\":\"$RESOURCE_TYPE\",\"resource_id\":\"$RESOURCE_ID\",\"name\":\"확인\""

FOUND=$(curl -s -X POST "$API/v1/guests/lookup" -H 'content-type: application/json' -H "X-Turnstile-Token: $TS_TOKEN1" -d "{$R}")
echo "$FOUND"
# {"handle":null}

HANDLE=$(curl -s -X POST "$API/v1/guests" -H 'content-type: application/json' \
  -H "X-Turnstile-Token: $TS_TOKEN2" \
  -d "{$R,\"password\":\"1\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["handle"])')

FLOW=$(curl -s "$API/auth/self-service/login/api" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
TOKEN=$(curl -s -X POST "$API/auth/self-service/login?flow=$FLOW" -H 'content-type: application/json' \
  -H "X-Turnstile-Token: $TS_TOKEN3" \
  -d "{\"method\":\"password\",\"identifier\":\"$HANDLE\",\"password\":\"1\"}" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["session_token"])')
JWT=$(curl -s "$API/auth/sessions/whoami?tokenize_as=api" -H "X-Session-Token: $TOKEN" \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["tokenized"])')
echo "$JWT" | python3 -c 'import base64,json,sys; p=sys.stdin.read().split(".")[1]; c=json.loads(base64.urlsafe_b64decode(p+"="*(-len(p)%4))); print(c["schema_id"], c.get("email"))'
# guest None

curl -s -o /dev/null -w '%{http_code}\n' "$API/v1/meetings/$RESOURCE_ID" -H "Authorization: Bearer $JWT"
# 428 (CONSENT_ENFORCED=false면 200)
CONSENT=$(curl -s "$API/v1/guests/me/consent" -H "Authorization: Bearer $JWT")
echo "$CONSENT"
# {"consent_version":"<CONSENT_VERSION>","consent_required":true,"consent_notice":null}
VERSION=$(echo "$CONSENT" | python3 -c 'import json,sys; print(json.load(sys.stdin)["consent_version"])')
curl -s -o /dev/null -w '%{http_code}\n' -X PUT "$API/v1/guests/me/consent" -H "Authorization: Bearer $JWT" \
  -H 'content-type: application/json' \
  -d "{\"version\":\"$VERSION\",\"age_over_14\":true,\"terms\":true,\"privacy\":true}"
# 204

curl -s -o /dev/null -w '%{http_code}\n' "$API/v1/users/me" -H "Authorization: Bearer $JWT"
# 403
curl -s -o /dev/null -w '%{http_code}\n' "$API/v1/meetings/$RESOURCE_ID" -H "Authorization: Bearer $JWT"
# 200
```

- 이름 찾기나 생성이 `403`이면 응답의 `error_type`을 봅니다. `GuestEntryRefusedError`는 리소스가 게스트를 받지 않는 것이고(미팅이면 공개 범위, `allow_guests`, 게스트 기간을 확인한다), `GuestVerificationFailedError`는 Turnstile 토큰(없음, 거절, 이미 쓴 토큰)입니다.
- 생성이 `503`이면 backend가 Turnstile 확인 주소나 Kratos admin API에 닿지 않는 것입니다. backend 로그를 봅니다.
- 동의 기록이 `409` `ConsentVersionMismatchError`면 `version`이 지금 동의해야 하는 버전과 다른 것입니다. `GET /v1/guests/me/consent`의 `consent_version`을 보냅니다.
- 로그인이 `403` `guest_verification_failed`면 `X-Turnstile-Token` 헤더가 없거나, Turnstile이 토큰을 받지 않았거나, 이미 쓴 토큰입니다.
- 로그인이 `400`이고 메시지 `id`가 `4000001`이면 로그인 훅이 거절한 것입니다. 훅 URL과 훅 토큰을 확인합니다(4.2).

### 4.4 회원

- 이메일을 인증한 회원으로 로그인하면 성공하고, backend 로그에 `/internal/kratos/hooks/login` 요청이 없습니다.
- 회원 JWT를 위와 같이 디코드하면 `schema_id`가 `default`입니다.

### 4.5 정리

```bash
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE "$API/v1/guests/me" -H "Authorization: Bearer $JWT" \
  -H "X-Turnstile-Token: $TS_TOKEN4"
# 204
curl -s -o /dev/null -w '%{http_code}\n' "$API/auth/sessions/whoami" -H "X-Session-Token: $TOKEN"
# 401
```

## 5. 장애 때 동작

| 상황 | 동작 |
|------|------|
| Kratos가 로그인 훅 URL에 닿지 않는다 | Kratos는 세 번 시도(약 3초)한 뒤 그 게스트의 로그인을 거절한다. 회원은 인증 여부와 상관없이 게스트가 없을 때와 같다(훅을 부르지 않는다) |
| Kratos가 설정 훅 URL에 닿지 않는다 | 게스트의 설정 변경이 거절된다. 회원 설정은 영향이 없다 |
| 훅 요청에 토큰이 없거나, 토큰의 서명·발급자·만료 시각이 맞지 않다 | backend가 `401`을 돌려주고 Kratos는 위와 같이 게스트 로그인·설정 변경을 거절한다 |
| 훅 토큰의 `aud`나 `sub`가 backend 설정과 다르다 | backend가 `403`을 돌려주고 Kratos는 위와 같이 게스트 로그인·설정 변경을 거절한다 |
| backend가 출처 확인을 쓰는데 훅 요청에 그 헤더가 없다 | backend가 훅 요청을 `403`으로 거절하고(로그에 `Origin verification failed`), Kratos는 위와 같이 게스트 로그인·설정 변경을 거절한다. 회원은 영향이 없다 |
| backend가 Kratos admin API에 닿지 않는다 | 게스트 생성이 `503`이고 게스트를 만들지 않는다. 게스트 폐기는 게스트 행만 지우고 identity 삭제 실패를 로그에 남긴다. 행이 없는 게스트 identity는 로그인할 수 없다. 이름 찾기는 Kratos를 부르지 않아 그대로 된다 |
| backend가 Kratos 공개 API에 닿지 않는다 | `/auth` 요청이 `502`다. 회원과 게스트 모두 로그인하거나 JWT를 받을 수 없다 |
| backend가 Turnstile 확인 주소에 닿지 않는다 | 게스트 단계(이름 찾기, 생성, 자기 삭제, 게스트 로그인 제출, 게스트 세션의 설정 제출)가 `503`이다. 게스트를 만들거나 지우지 않고, 제출을 Kratos에 넘기지 않는다. 이미 받은 세션으로 JWT 받기와 회원 로그인은 그대로 된다 |

## 6. 로컬에서 켜기

```bash
python scripts/gen_dev_jwks.py
docker compose -f compose.kratos.yaml -f compose.kratos.guest.yaml up -d
```

backend는 `compose.kratos.yaml`의 환경 변수에 다음을 더해 `0.0.0.0:2614`에서 실행합니다(Kratos 컨테이너가 `host.docker.internal:2614`로 훅을 부른다).

```bash
GUEST_ENABLED=true
KRATOS_ADMIN_URL=http://127.0.0.1:4434
KRATOS_HOOK_JWT_AUDIENCE=kratos-hooks
KRATOS_HOOK_JWT_SUBJECTS=<훅 호출용 클라이언트의 id>
TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA
```

저장소의 로컬 Kratos 설정(`dev/kratos/kratos.guest.yml`)은 훅 요청에 `X-Kratos-Hook-Key`만 싣고 훅 토큰을 싣지 않습니다. 이 설정으로는 backend가 훅 요청을 `401`로 거절해 게스트 로그인과 설정 변경이 실패합니다. 게스트 로그인까지 확인하려면 훅 토큰을 싣는 인증 서버를 함께 띄웁니다.

게스트는 `allow_guests`를 켠 `public` 미팅에서 만들 수 있습니다. 그 밖의 리소스에서는 이름 찾기와 생성이 `403`입니다.
