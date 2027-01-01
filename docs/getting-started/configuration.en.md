# Configuration

This guide covers all configuration options available in Hipster Timer Backend.

## Environment Variables

Configuration is done via `.env` file or environment variables.

## Environment Mode

| Variable | Description | Default |
|----------|-------------|---------|
| `ENVIRONMENT` | Runtime environment (`development`, `staging`, `production`) | `development` |

!!! warning "Warning"
    **Production Mode**: When `ENVIRONMENT=production`, the following settings are automatically applied:
    - `DEBUG` → `False`
    - `OPENAPI_URL` → `""` (disabled)
    - `DOCS_URL` → `""` (disabled)
    - `REDOC_URL` → `""` (disabled)
    - `GRAPHQL_ENABLE_PLAYGROUND` → `False`
    - `GRAPHQL_ENABLE_INTROSPECTION` → `False`

## Core Settings

| Variable | Description | Default |
|----------|-------------|---------|
| `DOCS_ENABLED` | Master switch for all API docs (Swagger, ReDoc, GraphQL Sandbox) | `True` |
| `DEBUG` | Enable debug mode | `True` |
| `OPENAPI_URL` | OpenAPI schema URL (empty string to disable) | `/openapi.json` |
| `DOCS_URL` | Swagger UI URL (empty string to disable) | `/docs` |
| `REDOC_URL` | ReDoc URL (empty string to disable) | `/redoc` |
| `LOG_LEVEL` | Log level | `INFO` |
| `HOLIDAY_API_SERVICE_KEY` | Korea Public Data Portal API key | - |
| `HOLIDAY_API_BASE_URL` | Holiday (KASI Public Data Portal) API base URL | `https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService` |
| `GRAPHQL_ENABLE_PLAYGROUND` | Enable GraphQL Sandbox | `True` |
| `GRAPHQL_ENABLE_INTROSPECTION` | Allow GraphQL introspection | `True` |

!!! warning "Applying HTTPS to already-deployed versions"
    The `HOLIDAY_API_BASE_URL` default is now `https://`, but **all builds up to the currently deployed tag (`v2026.06.12-cfa3200`) ship the `http://` default**. If you run one of those versions, inject the HTTPS address directly via an environment variable until you upgrade the build, so the API key (`HOLIDAY_API_SERVICE_KEY`) and responses are not sent in cleartext.

    ```bash
    HOLIDAY_API_BASE_URL=https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService
    ```

## Database Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | DB connection string | `sqlite:///./schedule.db` |
| `POOL_SIZE` | Connection pool size | `5` |
| `MAX_OVERFLOW` | Max overflow connections | `10` |
| `DB_POOL_PRE_PING` | Validate connections before use | `True` |
| `DB_POOL_RECYCLE` | Connection recycle time (seconds) | `3600` |
| `DB_KEEPALIVE_INTERVAL_SECONDS` | Interval (seconds) for periodic keep-alive `SELECT 1`; `0` or less disables it | `0` |

**Database URL Examples:**

```bash
# SQLite (development)
DATABASE_URL=sqlite:///./schedule.db

# PostgreSQL (production)
DATABASE_URL=postgresql://user:password@localhost:5432/dbname
```

On PostgreSQL, requests that only read open their transaction `READ ONLY`. PostgreSQL refuses writes and row locks in that transaction. SQLite has no such distinction.

!!! tip "DB Keep-Alive (prevent idle auto-pause)"
    Some managed/serverless databases automatically pause an instance (or drop idle
    connections) after a period without traffic. Set `DB_KEEPALIVE_INTERVAL_SECONDS`
    to a positive value (seconds) to run a lightweight `SELECT 1` on that interval and
    keep the database awake. A value of `0` (the default) or any negative value disables it.

    Seconds conversion:

    | Interval | Seconds |
    |----------|---------|
    | 5 minutes | `300` |
    | 1 hour | `3600` |
    | 6 hours | `21600` |
    | 12 hours | `43200` |
    | 1 day | `86400` |
    | (ref) 7 days = Supabase pause threshold | `604800` |

    Keep the interval well below the pause threshold (7 days). `86400` (1 day) is a
    good default so a single missed ping (app restart/outage) still leaves plenty of margin.

## Authentication (OIDC)

| Variable | Description | Default |
|----------|-------------|---------|
| `OIDC_ENABLED` | Enable OIDC authentication | `True` |
| `OIDC_ISSUER_URL` | Must equal the token `iss` exactly: the authentication server's public URL followed by `/` (e.g. `https://auth.example.com/`) | - |
| `OIDC_AUDIENCE` | Value that must be in the token `aud`: the audience set when registering the app client. When empty, `aud` is not checked | - |
| `OIDC_DISCOVERY_URL` | Discovery document URL. Public keys (`jwks_uri`) and `token_endpoint` are read from it | `.well-known/openid-configuration` under the issuer |
| (token `schema_id`) | Not a setting. The backend refuses tokens without a `schema_id` claim (a non-empty string) with 401. The authentication server sets it ([Authentication guide](../guides/auth.ko.md)) | - |
| `OIDC_JWKS_CACHE_TTL_SECONDS` | Cache TTL of the discovery document and public keys. A token whose `kid` is not cached makes the backend fetch the public keys again | `3600` |
| `OIDC_JWT_ALGORITHMS` | Accepted token signature algorithms, comma-separated. Allowed values are `RS256`, `RS384`, `RS512`, `ES256`, `ES384`, `ES512`, `ML-DSA-44`, `ML-DSA-65` and `ML-DSA-87`. An empty list or any other name fails startup ([Token verification](../guides/auth.ko.md#3-토큰-검증), [Post-quantum](../deployment/post-quantum.md)) | `RS256,RS384,RS512,ES256,ES384,ES512` |
| `MCP_RESOURCE` | Public URL of the MCP server (its resource identifier). Published as `resource` in the Protected Resource Metadata; tokens MCP clients get must have this value in `aud` (e.g. `https://mcp.example.com`, `https://api.example.com/mcp`). Tokens with this value in `aud` are accepted only on MCP routes and get 401 on every other route. When empty, the MCP server (`/mcp` and the metadata) returns 404 and nothing else changes. Startup fails when it has a query, a fragment or a trailing `/`, or equals `OIDC_AUDIENCE` or `KRATOS_HOOK_JWT_AUDIENCE` ([MCP server](../guides/mcp.ko.md)) | - |
| `MCP_READ_SCOPE` | Scope required on MCP routes; enough for the list and get tools | `mcp:read` |
| `MCP_WRITE_SCOPE` | Scope additionally required for requests that change data on MCP routes (the create, update and delete tools) | `mcp:write` |
| `MCP_VISIBILITY_SCOPE` | Scope required instead of the write scope by the visibility tool (`set_visibility`). All three scope names must be printable ASCII without spaces, commas, double quotes or backslashes, must not be `openid`, `offline` or `offline_access`, and must differ from each other, or startup fails | `mcp:visibility` |
| `MCP_APP_URL` | URL of the app where users open meetings, agree to the terms and cancel account deletion. Used for the share link (`url`, `<URL>/meetings/<meeting id>`) in meeting tool results and put in the `hint` of the consent-required (428) and deletion-pending (423) tool errors; when empty, meeting results have no `url` and the hint has no URL. Startup fails unless it is an http(s) URL without spaces or control characters ([MCP server](../guides/mcp.ko.md)) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_URL` | The authentication server's `/identity/` URL (e.g. `https://auth.example.com/identity/`); the authentication server's admin API is called under it. Used to revoke sessions and delete identities on account deletion, and to create and delete guest identities. When empty, it is not called and identity deletion of purged accounts stays pending until it is set | - |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID` | Id of the client that gets admin API tokens. When set, each admin request carries `Authorization: Bearer` with a token from the issuer's `token_endpoint` by the `client_credentials` grant. When empty, requests carry no such header (admin listener) ([Kratos admin API](../guides/auth.ko.md#kratos-admin-api)) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET` | Secret of that client (sent with `client_secret_post`) | - |
| `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE` | `audience` of the token request. When any of the three is set, all three and `OIDC_ISSUER_URL` are required or startup fails | - |
| `GUEST_ENABLED` | Turns on guest accounts. When on, startup fails without `HIPSTER_TIMER_AUTH_ADMIN_URL`, `KRATOS_HOOK_JWT_AUDIENCE`, `KRATOS_HOOK_JWT_SUBJECTS`, `KRATOS_GUEST_SCHEMA_ID`, `TURNSTILE_SECRET_KEY`, `OIDC_ISSUER_URL` and `OIDC_AUDIENCE`, or when `KRATOS_HOOK_JWT_AUDIENCE` equals `OIDC_AUDIENCE`. When off, `/v1/guests/*` and `/internal/kratos/hooks/*` return 404 and guest tokens get 403 ([Guest guide](../guides/guest.ko.md)) | `False` |
| `KRATOS_GUEST_SCHEMA_ID` | Kratos identity schema id of guests. A token whose `schema_id` equals it is a guest | `guest` |
| `KRATOS_HOOK_JWT_AUDIENCE` | Value that must be in the `aud` of the `Authorization: Bearer` token on Kratos hook requests. The token's issuer and signing keys are those of member tokens. Must differ from `OIDC_AUDIENCE` | - |
| `KRATOS_HOOK_JWT_SUBJECTS` | Accepted `sub` values of that token (the hook client's id), comma-separated | - |
| `TURNSTILE_SECRET_KEY` | Secret key of the Cloudflare Turnstile widget. Verifies the `X-Turnstile-Token` header on the guest steps (lookup, creation, self-deletion). With a Cloudflare testing key, tokens are not recorded as used. Required when `GUEST_ENABLED=true` | - |
| `TURNSTILE_VERIFY_URL` | Turnstile token verification endpoint | `https://challenges.cloudflare.com/turnstile/v0/siteverify` |
| `ACCOUNT_DELETION_GRACE_DAYS` | Days between an account deletion request and the purge | `3` |
| `UNVERIFIED_SIGNUP_RETENTION_HOURS` | Hours after which the purge run deletes sign-ups whose email was never verified | `24` |
| `ACCOUNT_PURGE_TOKEN` | `X-Purge-Token` value for `POST /internal/accounts/purge`. When empty, that endpoint returns 404 | - |

> 📖 **Detailed Guide**: [Authentication Guide](../guides/auth.ko.md)

## Terms Consent

| Variable | Description | Default |
|----------|-------------|---------|
| `CONSENT_VERSION` | Version (effective date) of the terms and privacy policy users consent to. Changing it asks every member and guest to consent again | `2026-11-19` |
| `CONSENT_ENFORCED` | Members and guests who have not consented to the version required now get `428` | `True` |
| `CONSENT_NEXT_VERSION` | Version of the announced next terms. Set together with `CONSENT_NEXT_EFFECTIVE_AT`; must differ from `CONSENT_VERSION` | - |
| `CONSENT_NEXT_EFFECTIVE_AT` | When the next terms take effect, as ISO-8601 with a time zone (e.g. `2027-01-01T00:00:00+09:00`, `2026-12-31T15:00:00Z`; a space between date and time is accepted). Numbers (Unix timestamps) are refused | - |
| `CONSENT_NEXT_URL` | Link to the changed document (or its change history). Only `http://` and `https://` are accepted, without whitespace or control characters | - |
| `CONSENT_NEXT_REQUIRES_RECONSENT` | When `True`, consent to `CONSENT_NEXT_VERSION` is required from the effective time. When `False`, the change is only announced and nobody is blocked | `True` |
| `CONSENT_NEXT_MESSAGE` | Notice text shown to clients as written (up to 1000 characters) | - |

An announced change is exposed as `consent_notice` in profile responses (`GET /v1/users/me`) and in the guest consent status (`GET /v1/guests/me/consent`). With `CONSENT_NEXT_REQUIRES_RECONSENT`, the required version switches to `CONSENT_NEXT_VERSION` at the effective time without a redeploy. The notice period is the operator's choice. The first startup with an announcement records its content and that time in `consent_announcement`; changing the content for the same version adds a row and keeps the earlier one. After the effective time, setting `CONSENT_VERSION` to the announced version and clearing `CONSENT_NEXT_*` gives the same result. Inconsistent settings (only one of version and time, a time without a time zone, a numeric time, the same version as `CONSENT_VERSION`, a URL that is not http(s) or contains whitespace or control characters, a URL or message without a version) fail startup. Empty and whitespace-only values count as unset, and surrounding whitespace is removed from the version and URL. The message is used as written.

## Realtime Delivery

| Variable | Description | Default |
|----------|-------------|---------|
| `REALTIME_BACKEND` | `inprocess`: deliver over this process's `/v1/ws/timers` sockets, `cloudflare`: push to the realtime Worker | `inprocess` |
| `REALTIME_PUSH_URL` | `cloudflare`: the Worker's push endpoint (e.g. `https://api.example.com/realtime/push`). When empty, nothing is pushed | - |
| `REALTIME_WORKER_CLIENT_ID` | Id of the client that gets the token for calls to the realtime Worker. Socket pushes and notification wake requests carry `Authorization: Bearer` with a token from the issuer's `token_endpoint` by the `client_credentials` grant. The Worker's `BACKEND_JWT_SUBJECTS` must contain this value | - |
| `REALTIME_WORKER_CLIENT_SECRET` | Secret of that client (sent with `client_secret_post`) | - |
| `REALTIME_WORKER_AUDIENCE` | `audience` of the token request; same value as the Worker's `BACKEND_JWT_AUDIENCE`. Startup fails when it equals `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE` or `NOTIFICATION_DISPATCH_JWT_AUDIENCE` | - |

With `ENVIRONMENT=production` and `REALTIME_BACKEND=cloudflare`, startup fails if `REALTIME_PUSH_URL`, any of the three `REALTIME_WORKER_*` values or `OIDC_ISSUER_URL` is empty.

> 📖 **Detailed Guide**: [Realtime Delivery](../development/realtime-adapter.md) (Korean)

!!! note "Verified email storage"
    When a token contains `email_verified=true` and an `email` claim, the backend stores the
    normalized verified email for email-based friend requests. This value is used only as a
    friend-request matching index and is not exposed through search, lists, or API responses.
    There is no separate HMAC secret setting.

## Web Push

Push notifications to installed web apps and browsers. Push is off when any of the three VAPID values is empty, and `enabled` in `GET /v1/push/config` is `false`.

| Variable | Description | Default |
|----------|-------------|---------|
| `VAPID_PUBLIC_KEY` | Public key browsers subscribe with (URL-safe Base64) | - |
| `VAPID_PRIVATE_KEY` | Private key paired with `VAPID_PUBLIC_KEY`. Keep it out of the repository | - |
| `VAPID_SUBJECT` | Address where push services can contact the operator. Startup fails unless it is a `mailto:` or `https://` address without spaces or angle brackets | - |
| `APP_BASE_URL` | Frontend URL opened when a notification is clicked. Startup fails unless it is an http(s) URL without spaces or control characters. Required when push is on | - |
| `PUSH_ENDPOINT_ALLOWED_HOSTS` | Push service hosts accepted in subscription endpoints, separated by commas. An entry starting with `*.` covers every host below it. Checked both when registering and when sending. When empty, no subscription is accepted; startup fails if an entry is not a host name, for example with a scheme, port or path | `fcm.googleapis.com,updates.push.services.mozilla.com,*.push.apple.com,*.notify.windows.com` |
| `PUSH_SUBSCRIPTION_LIMIT` | Subscriptions per user (1 or more). Beyond it, the subscriptions registered least recently are deleted first | `20` |
| `NOTIFICATION_INSTANT_HOURLY_LIMIT` | Instant notifications (friend request, request accepted) sent to each recipient per hour (1 or more). Notifications beyond it are not sent, and not sent later either | `20` |
| `NOTIFICATION_WAKER` | What triggers sending notifications. `inprocess`: the backend process sends them when they are due, `external`: they are sent when an outside scheduler calls `POST /internal/notifications/dispatch`. Startup fails on any other value | `inprocess` |
| `NOTIFICATION_WAKE_URL` | `external`: http(s) URL of the scheduler that is told the next due time (e.g. `https://api.example.com/realtime/wake`). When set, the three `REALTIME_WORKER_*` values and `OIDC_ISSUER_URL` are required or startup fails. When empty, the scheduler is not told | - |
| `NOTIFICATION_DISPATCH_JWT_AUDIENCE` | Value that must be in the `aud` of the `Authorization: Bearer` token on `POST /internal/notifications/dispatch`. The token's issuer and signing keys are those of member tokens. Startup fails when it equals `OIDC_AUDIENCE`, `KRATOS_HOOK_JWT_AUDIENCE`, `MCP_RESOURCE` or `REALTIME_WORKER_AUDIENCE` | - |
| `NOTIFICATION_DISPATCH_JWT_SUBJECTS` | Accepted `sub` values of that token (the scheduler's client id), comma-separated. When either of the two is empty, that endpoint returns 404 | - |

With push on, startup fails if the two keys are not a pair or `APP_BASE_URL` is empty.
`external` needs `NOTIFICATION_DISPATCH_JWT_*` to send notifications ([Push notifications](../development/notification.md#62-external), Korean).

Create the keys with the command below and put the two printed lines in the environment. Changing the keys makes existing subscriptions unusable, so every device has to subscribe again.

```bash
python scripts/generate_vapid_keys.py
```

## Rate Limiting

**HTTP Rate Limiting:**

| Variable | Description | Default |
|----------|-------------|---------|
| `RATE_LIMIT_ENABLED` | Enable rate limiting | `True` |
| `RATE_LIMIT_DEFAULT_WINDOW` | Default window size (seconds) | `60` |
| `RATE_LIMIT_DEFAULT_REQUESTS` | Default max requests per window | `60` |

**WebSocket Rate Limiting:**

| Variable | Description | Default |
|----------|-------------|---------|
| `WS_RATE_LIMIT_ENABLED` | Enable WebSocket rate limiting | `True` |
| `WS_CONNECT_WINDOW` | Connection limit window (seconds) | `60` |
| `WS_CONNECT_MAX` | Max connections per window | `10` |

> 📖 **Detailed Guide**: [Rate Limiting Guide](../development/rate-limit.ko.md)

## Proxy Settings (Cloudflare / Trusted Proxy) { #proxy-settings }

| Variable | Description | Default |
|----------|-------------|---------|
| `PROXY_FORCE` | Enforce proxy usage (block direct access) | `False` |
| `CF_ENABLED` | Enable Cloudflare proxy mode | `False` |
| `CF_IP_CACHE_TTL` | Cloudflare IP list cache TTL (seconds) | `86400` |
| `TRUSTED_PROXY_IPS` | Trusted proxy IPs (comma-separated, CIDR supported) | `""` |
| `ORIGIN_VERIFY_HEADER` | Custom header name for origin verification (optional) | `""` |
| `ORIGIN_VERIFY_SECRET` | Secret value for origin verification header | `""` |

## CORS (Cross-Origin Resource Sharing)

| Variable | Description | Default |
|----------|-------------|---------|
| `CORS_ALLOWED_ORIGINS` | Allowed origins (comma-separated) | Development defaults |
| `CORS_ALLOW_CREDENTIALS` | Allow credentials (cookies, etc.) | `False` |
| `CORS_ALLOW_METHODS` | Allowed HTTP methods (comma-separated) | `*` |
| `CORS_ALLOW_HEADERS` | Allowed headers (comma-separated) | `*` |

!!! warning "Warning"
    `CORS_ALLOWED_ORIGINS="*"` and `CORS_ALLOW_CREDENTIALS=true` cannot be used together.

!!! tip "Tip"
    When using WebSocket, include `ws://` or `wss://` URLs in `CORS_ALLOWED_ORIGINS`.

## Example .env File

```bash
# Environment
ENVIRONMENT=development

# Database
DATABASE_URL=sqlite:///./schedule.db

# Authentication (Development - disabled)
OIDC_ENABLED=false

# Rate Limiting
RATE_LIMIT_ENABLED=true
RATE_LIMIT_DEFAULT_WINDOW=60
RATE_LIMIT_DEFAULT_REQUESTS=60

# Logging
LOG_LEVEL=INFO
```

## Production Configuration

For production deployment, see the [Production Guide](../deployment/production.md).
