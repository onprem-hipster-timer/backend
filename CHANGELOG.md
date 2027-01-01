# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Web Push subscription API**: members register a browser's push subscription with `PUT /v1/push/subscriptions` (body `endpoint`, `keys`, `locale`, `timezone`) and delete it with `DELETE /v1/push/subscriptions` (body `endpoint`; 404 when the caller has no such subscription). Registering the same `endpoint` again replaces its contents and makes the current user its owner. `endpoint` must be an https URL of an allowed push service (otherwise 422). `GET /v1/push/config` returns `enabled` and `vapid_public_key`. `POST /v1/push/test` sends a test notification to all of the caller's subscriptions, returns the result of each, and deletes subscriptions that the push service reports as gone (404, 410) or has rejected 3 or more times in a row over more than a day. Guest tokens get 403. Docs: `docs/api/rest-api.ko.md`, `docs/api/rest-api.en.md`.
- **Web Push settings**: `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT` turn push on; while any of them is empty, `enabled` is `false` and registering and test sending return 404. `APP_BASE_URL` (required when push is on) is the frontend URL opened from a notification, `PUSH_ENDPOINT_ALLOWED_HOSTS` lists the accepted push service hosts, and `PUSH_SUBSCRIPTION_LIMIT` (default 20) is the number of subscriptions per user, beyond which the least recently registered are deleted. Startup fails when a value is malformed or the two keys are not a pair. `python scripts/generate_vapid_keys.py` prints a new key pair. Docs: `docs/getting-started/configuration.ko.md`, `docs/getting-started/configuration.en.md`.
- **Push subscriptions in account purge**: purging an account (`POST /internal/accounts/purge`) also deletes its push subscriptions.
- **Friend request and accept notifications**: when push is on, a friend request (by friend code or email) sends a notification to all of the addressee's push subscriptions, and accepting it sends one to the requester's. They are sent after the request is committed, by a background task in the backend process; a request that is cancelled, rejected or removed before sending is not notified, a temporary push service error is tried up to 3 times, and a notification not sent within 24 hours is dropped. API responses are unchanged. Notifications are kept in the new `notification` table (Alembic migration `e5b2f7a94c18`) and deleted when the recipient's account is purged. Docs: `docs/development/domain-events.ko.md`.
- **Timer end notification**: when push is on, a running timer sends a notification to all of its owner's push subscriptions when its allocated time ends. Pausing, completing, cancelling or deleting the timer before then removes the notification; resuming it or changing `allocated_duration` moves it to the new end time. It is dropped when it cannot be sent within 10 minutes of the end, and `NOTIFICATION_INSTANT_HOURLY_LIMIT` does not apply. Creating a subscription, or taking over one that belonged to another user, also schedules it for the new owner's timers that are already running. Sending it does not change the timer, and timer API responses and WebSocket events are unchanged. Docs: `docs/development/notification.ko.md`.
- **`NOTIFICATION_INSTANT_HOURLY_LIMIT`** (default 20, 1 or more): number of friend request and accept notifications sent to each recipient per hour. Notifications beyond it are not sent. Docs: `docs/getting-started/configuration.ko.md`, `docs/getting-started/configuration.en.md`.
- **External notification scheduler**: `NOTIFICATION_WAKER=external` (default `inprocess`) turns off the background task that sends notifications, for hosting that stops the backend while it has no requests. After a commit that schedules a notification, the backend posts `{"due_at": "<UTC ISO 8601>"}` to `NOTIFICATION_WAKE_URL`; a failure is logged as `notification_wake_failed` and does not fail the request. The scheduler calls `POST /internal/notifications/dispatch`, which sends what is due and returns `sent`, `skipped`, `failed` and `next_due_at`. That endpoint takes `Authorization: Bearer <JWT>` from the same issuer as member tokens, with `NOTIFICATION_DISPATCH_JWT_AUDIENCE` in `aud` and a `sub` listed in `NOTIFICATION_DISPATCH_JWT_SUBJECTS`: 401 for a missing or invalid token, 403 for another `aud` or `sub`, 404 while either setting is empty. The realtime-worker repository provides a scheduler. Docs: `docs/development/notification.ko.md`.

### Changed

- **Token on calls to the realtime Worker (breaking)**: with `REALTIME_BACKEND=cloudflare`, pushes carry an access token that the backend gets from the issuer's `token_endpoint` by the `client_credentials` grant, instead of a shared secret. Operators must register a client for the backend on the authentication server and set `REALTIME_WORKER_CLIENT_ID`, `REALTIME_WORKER_CLIENT_SECRET` and `REALTIME_WORKER_AUDIENCE` (different from every other audience setting), and deploy a realtime Worker that accepts this token, with the same audience in `BACKEND_JWT_AUDIENCE` and the client id in `BACKEND_JWT_SUBJECTS`. In production, startup fails without these three settings, `REALTIME_PUSH_URL` or `OIDC_ISSUER_URL`. Docs: `docs/development/realtime-adapter.ko.md`.
- **Friend request and accept commit before the response**: `POST /v1/friends/requests` and `POST /v1/friends/requests/{friendship_id}/accept` respond after their changes are committed. Status codes and bodies are unchanged.

### Removed

- **`REALTIME_PUSH_SECRET` (breaking)**: the setting is no longer read. An environment variable of that name is ignored, but the key left in a `.env` file stops startup, so remove it there.

---

## [v2026.12.29-9bacb9d] - 2026-12-29

### Changed

- **`set_visibility` description**: the tool description lists the levels and says that the people an item is shared with stay only while the level stays the same; changing the level discards the lists of the previous level.

---

## [v2026.12.29-a9ffdc8] - 2026-12-29

### Changed

- **`openWorldHint` on MCP tools**: `tools/list` gives `openWorldHint: true` to the tools that can change what other people see: `set_visibility`, `update_schedule`, `update_todo`, `update_meeting`, `join_meeting` and `set_meeting_availability`. Every other tool keeps `false`. Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`.
- **`set_visibility` description**: the tool description says who sees a public item (every signed-in user; a public meeting also people who are not signed in) and that the tool is for when the user asks to change who can see an item.

---

## [v2026.12.29-fd8ec53] - 2026-12-29

### Changed

- **`destructiveHint` on MCP read tools**: `tools/list` gives every read tool `destructiveHint: false`, so each tool states `readOnlyHint`, `destructiveHint` and `openWorldHint`. Write tools are unchanged. Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`.

---

## [v2026.12.23-3c9e353] - 2026-12-23

### Changed

- **`set_visibility` description**: the MCP tool's description limits its use to what the user has explicitly asked for. Its arguments, required scope and result are unchanged.

---

## [v2026.12.22-fd8d0e9] - 2026-12-22

### Changed

- **Image dependencies in a virtual environment**: `Dockerfile` installs `requirements.txt` into a virtual environment at `/opt/venv` in a separate build stage and copies only that environment into the image, so pip no longer warns about running as root during the build. `/opt/venv/bin` comes first on `PATH`; `python`, `pip`, `uvicorn` and `alembic` in the container (the default command, commands passed to the entrypoint such as the migration job, `scripts/check_pq_key_exchange.py`) run from it. The packages are no longer in the system `site-packages`: an image built `FROM` this one adds packages with the `pip` on `PATH`, not `/usr/local/bin/pip`. The entrypoint, user switch, port, volume and the other environment variables are unchanged.
- **Pinned gosu**: `Dockerfile` takes `gosu` 1.20 from its GitHub release (`gosu-amd64`, `gosu-arm64`) with `ADD --checksum`, using the values from the release's signed `SHA256SUMS`, instead of installing the unpinned Debian package (1.17) with `apt-get`; the build no longer runs `apt-get`. `gosu` is at `/usr/local/bin/gosu` instead of `/usr/sbin/gosu`, and the entrypoint still finds it on `PATH`. The image builds for `linux/amd64` and `linux/arm64`, the platforms the workflow publishes. Dependabot does not update `gosu`; the comment above the checksums in `Dockerfile` lists the steps for a new release.

---

## [v2026.12.17-483e9cd] - 2026-12-17

### Security

- **Runtime dependency updates**: the lockfiles move `anyio` to 4.16.0, `certifi` to 2026.11.20, `graphql-core` to 3.3.2, `opentelemetry-api` to 1.45.2 and `mako` to 1.4.3, at or above the versions named in their security advisories. All five come in through other packages (FastAPI, HTTPX, Strawberry, Alembic, MCP); `requirements.in` is unchanged.

### Changed

- **FastAPI 0.168.1**: the lockfiles move `fastapi` from 0.165.0 to 0.168.1. It imports the OpenTelemetry logs API from `opentelemetry.logs` when `opentelemetry-api` provides it (1.46 and later) and from `opentelemetry._logs` otherwise. REST, GraphQL and MCP behaviour is unchanged.
- **Alembic path separator**: `alembic.ini` sets `path_separator = os` in place of the deprecated `version_path_separator`; `prepend_sys_path` and `version_locations` are split on `os.pathsep`. The deploy treats this as a migration change and waits for the migration approval; no revision is added.
- **Lockfiles without extras**: `requirements.txt` and `requirements-dev.txt` are compiled with `pip-compile --strip-extras` (recorded in their headers, which Dependabot reads), so they list `uvicorn`, `sqlalchemy`, `psycopg` and others without `[extra]`; the packages those extras pull in stay pinned on their own lines and the installed set is the same. The commands in `README.md` and `README.ko.md` include the option.
- **`MISSING` from `pydantic`**: the Update DTOs, `UpdateMixin` and their tests import `MISSING` from `pydantic` instead of `pydantic.experimental.missing_sentinel`, which is deprecated since Pydantic 2.14. Docs: `docs/development/missing-sentinel.ko.md`.
- **Recurrence end applied while expanding**: a recurring schedule's `recurrence_end` is applied while its occurrences are expanded instead of being appended to the rule as `UNTIL`, so a rule with `COUNT` is no longer combined with `UNTIL` (RFC 5545 forbids both; python-dateutil deprecates it). The occurrences are the same: the series ends at `COUNT` or `recurrence_end`, whichever comes first, and a rule with its own `UNTIL` keeps ignoring `recurrence_end`. Tests: `tests/domain/schedule/test_recurring_schedule.py`.
- **Pinned image base**: `Dockerfile` builds from `python:3.14-slim` pinned by digest, so the weekly Dependabot `docker` update reads it and refreshes the digest. It ignores Python minor and major versions; moving to another Python version is done together with recompiling the lockfiles and the Python version in CI. `Dockerfile` no longer takes the `PYTHON_VERSION` build argument; `Dockerfile.test` still does, for the version matrix.
- **Compose image updates**: a weekly Dependabot `docker-compose` update refreshes the digest-pinned images in `docker-compose.test.yaml`, `docker-compose.python-matrix.yaml` and `docker-compose.pq-key-exchange.yaml`; PostgreSQL major versions stay as set in each file.
- **Post-quantum key exchange check**: `.github/workflows/pq-key-exchange.yml` no longer runs every Monday; it runs on PRs and `main` pushes that change `Dockerfile`, `requirements.txt` or the check, which includes Dependabot PRs that move the pinned image digests.
- **Pinned workflow actions**: every external action in `.github/workflows/` is pinned to a commit SHA with its version in a comment; the weekly Dependabot `github-actions` update bumps both.

---

## [v2026.12.11-791f89d] - 2026-12-11

### Added

- **Share link in MCP meeting results**: when `MCP_APP_URL` is set, every meeting in an MCP tool result (`create_meeting`, `get_meeting`, `update_meeting`, each item of `list_meetings`) carries `url` = `<MCP_APP_URL>/meetings/<meeting id>`, the app's meeting page that the share button copies; a trailing slash in the setting is not doubled. `url` is also present with `full: true`. When `MCP_APP_URL` is empty there is no `url`. The `create_meeting` and `get_meeting` descriptions say `url` is the link to share with participants. REST responses and `delete_meeting` are unchanged. Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`.
- **Partial visibility change**: `PATCH /v1/visibility/{resource_type}/{resource_id}` changes only the fields given and returns `VisibilityRead` like `PUT`. Body (`VisibilityPatch`, every field optional): `level`, `add_user_ids`, `remove_user_ids`, `add_emails`, `remove_emails`, `add_domains`, `remove_domains`. Without `level` the level stays (`private` for an item with no setting). While the level stays, each list is the current list plus `add_*` minus `remove_*`; adding an entry already there or removing one that is not there changes nothing. Changing to a different level clears the lists of the previous level and `add_*` start from empty. Entries for a list the resulting level does not use (user ids outside `selected`, emails and domains outside `allowed_emails`) return 422 `VisibilityListNotForLevelError` and nothing changes. A body with no field returns 422. Emails and domains are normalized like `PUT`; `add_user_ids` accepts friends only (400 `CannotShareWithNonFriendError`). Owner only; anything else is the same 404 `VisibilityNotFoundError`. `PUT`, `GET` and `DELETE` are unchanged. Guide: `docs/guides/visibility.ko.md`.
- **MCP tool `set_visibility`**: changes who can see one of the user's schedules, todos or meetings through `PATCH /v1/visibility/{resource_type}/{resource_id}` (arguments `resource_type`, `resource_id` and the body as `changes`); needs `MCP_VISIBILITY_SCOPE` instead of the write scope. Only the fields given change, so people it is already shared with stay unless removed with `remove_*`; the description says which lists go with which level and that changing `level` to a different level discards the lists of the previous level. Only the owner can change it; anything else is the same 404 as a missing item. The tool description asks the agent to get the user's explicit permission first, and the server instructions say so too. The `create_meeting` and `get_meeting` descriptions say a new meeting is private and `allow_guests` needs public visibility. MCP tools now accept a path parameter that is a string enum as well as a UUID: a value outside the enum is a 422 at `["path", name]` without a REST request, and a missing path argument is reported at `["path", name]`. A tool can narrow an enum path parameter to some of its values with `McpTool.path_enums`; the tool's `inputSchema` lists only those. `set_visibility` takes `resource_type` `schedule`, `todo` or `meeting`; `timer` is the same 422 as any other value outside them. For a recurring schedule `resource_id` is the occurrence's `parent_id` and the visibility applies to the whole series; an occurrence's own `id` is the same 404 as a missing item. Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`.
- **MCP tool `get_visibility`**: reads the visibility of one of the user's schedules, todos or meetings through `GET /v1/visibility/{resource_type}/{resource_id}` (arguments `resource_type`, `resource_id`, `full`); a read tool that needs only the read scope. `resource_type` and `resource_id` take the same values as `set_visibility`, including the recurring schedule's `parent_id`. An own item whose visibility was never set is the same 404 as a missing item, and the tool description says that means private. Docs: `docs/guides/mcp.ko.md`.
- **MCP visibility scope**: new setting `MCP_VISIBILITY_SCOPE` (default `mcp:visibility`), validated like the other MCP scope names; startup fails when any of the three contains a comma or is `openid`, `offline` or `offline_access`; startup fails when any two of `MCP_READ_SCOPE`, `MCP_WRITE_SCOPE` and `MCP_VISIBILITY_SCOPE` are equal. `set_visibility` requires the read and visibility scopes and does not accept the write scope in its place; the visibility scope does not allow the other write tools. A missing scope gives 403 with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<read> <visibility>", ...` before the tool runs, and is checked again before the write session opens. `scopes_supported` in the protected resource metadata and the `scope` of the 401 challenge (`WWW-Authenticate: Bearer scope="<read> <write> <visibility>", ...`, also with `error="invalid_token"`) list the three scopes. `tools/list` lists every tool whatever the token's scopes. A tool declares the scope it needs with `McpTool.scope` (the setting name). Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`, `docs/guides/auth.ko.md`, `docs/getting-started/configuration.ko.md`, `docs/getting-started/configuration.en.md`.

---

## [v2026.12.11-3a20b58] - 2026-12-11

### Added

- **Account hints in MCP tool errors**: the tool errors for an account the REST route refuses (428 `consent_required`, 423 `account_deletion_pending`, 401 `account_deleted`) carry a `hint` next to `status_code` and `detail`, telling the agent what to ask the user: agree to the terms in the app (reconnecting does not help), cancel the deletion in the app, or that the account cannot be used. New setting `MCP_APP_URL` (empty by default) puts the app's URL into the consent and deletion hints; startup fails unless it is an http(s) URL without spaces or control characters. The server instructions tell the agent to pass the hint on. REST responses are unchanged. Docs: `docs/guides/mcp.ko.md`, `docs/getting-started/configuration.ko.md`.

### Changed

- **Smaller MCP tool results**: tool results leave out keys whose value is null, also in nested objects; the list envelope (`items`, `total`, `next_offset`) is unchanged, so the last part still has `"next_offset": null`. `owner_id` and `is_shared` appear only on items another user shared (`is_shared` true); `visibility_level` stays when it has a value. `created_at` and `updated_at` are left out of every tool result, also in nested objects. The `schedules` of a todo hold only `id`, `start_time` and `end_time`. The read tools (`list_*`, `get_*`) take `full` (boolean, default false); with `full: true` they return the REST response as it is, `created_at` and `updated_at` included (list tools keep the envelope and `limit`/`offset`, only the items are not reduced). Write tools do not take `full` (422 unknown argument), and a non-boolean `full` is a 422. The server instructions name the keys left out and `full`. REST responses are unchanged. Docs: `docs/guides/mcp.ko.md`, `docs/development/mcp-tools.ko.md`.

---

## [v2026.12.11-0a77825] - 2026-12-11

### Added

- **Todo list status and deadline filters**: `GET /v1/todos` takes `status` (one or more of `UNSCHEDULED`, `SCHEDULED`, `DONE`, `CANCELLED`; another value is 422), `deadline_start` (inclusive) and `deadline_end` (exclusive). Bounds without an offset are UTC. With either bound, todos without a deadline are left out. For the user's own todos these filters are judged together with `tag_ids`, and ancestors of matching todos come with `include_reason` `ANCESTOR`; shared todos are returned only when they match. `list_todos` in MCP takes the same arguments. Docs: `docs/guides/todo.ko.md`, `docs/guides/mcp.ko.md`.

---

## [v2026.12.11-5a2ad69] - 2026-12-11

### Added

- **All-day schedules in MCP tools**: the `schedule` body of `create_schedule` and the `changes` body of `update_schedule` take `all_day` (`start_date`, optional `end_date`, `YYYY-MM-DD`), which fills `start_time` with 00:00 of `start_date` and `end_time` with 23:59 of `end_date` (`start_date` when omitted) in the `timezone` argument; `all_day` is not sent to the REST route. With `all_day`, `timezone` is required and `start_time`/`end_time` must not be given, and `end_date` must not be before `start_date` (422 tool error); an invalid `timezone` gives the REST route's 400. In these cases the REST route is not called. `create_schedule` no longer lists `start_time` and `end_time` as required in its `inputSchema`; without `all_day` the REST route still requires them. Docs: `docs/guides/mcp.ko.md`.
- **Meeting tools in MCP**: `list_meetings` (`GET /v1/meetings`), `get_meeting` (`GET /v1/meetings/{meeting_id}`), `create_meeting` (`POST /v1/meetings`, body `meeting`), `update_meeting` (`PATCH /v1/meetings/{meeting_id}`, body `changes`) and `delete_meeting` (`DELETE /v1/meetings/{meeting_id}`), with the same results, errors and access rules as the REST routes. When the body has `mode` `daily`, `start_time` and `end_time` are set to `00:00`; with `weekly`, also `end_date` to `start_date` + 6 days. Giving a field the mode sets, or `weekly` without `start_date`, is a 422 tool error without calling the REST route; other fields are checked by the REST route. `create_meeting` no longer lists `end_date`, `start_time` and `end_time` as required in its `inputSchema`. Docs: `docs/guides/mcp.ko.md`.
- **Tag group list in MCP**: `list_tag_groups` (`GET /v1/tags/groups`) lists the user's tag groups with their tags, with `limit` and `offset`. The descriptions of `tag_ids` (`list_schedules`, `list_todos`) and `group_ids` (`list_schedules`) name it as the source of the ids. Docs: `docs/guides/mcp.ko.md`.
- **Todo group list in MCP**: `list_todo_groups` (`GET /v1/todos/groups`) lists the user's existing todo groups, the default group first, with `limit` and `offset`. A read tool call does not create the default group (`GET /v1/todos/groups` still does for other requests), so a user without one gets an empty list. The description of `todo_group_ids` (`list_todos`) names it as the source of the ids. Docs: `docs/guides/mcp.ko.md`.

### Fixed

- **Meeting routes for MCP tool calls**: the meeting routes that also serve guests and signed-out visitors (`GET /v1/meetings/{meeting_id}` and the other `shared_router` routes) take the user verified on `/mcp` for an MCP tool call, instead of treating the call as a signed-out visitor.

---

## [v2026.12.06-f101bd2] - 2026-12-06

### Added

- **Post-quantum key exchange check**: `docker compose -f docker-compose.pq-key-exchange.yaml run --rm --build check` runs `scripts/check_pq_key_exchange.py` in the image built from `Dockerfile` and checks that asyncpg and psycopg connect to a PostgreSQL server, and httpx to an HTTPS server, that accept only TLS 1.3 with X25519MLKEM768. It first checks that both servers refuse a connection offering only X25519, and names each connection that fails. `.github/workflows/pq-key-exchange.yml` runs it on pull requests and `main` pushes that change `Dockerfile`, `requirements.txt` or the check, and weekly. Docs: `docs/development/testing.ko.md`.
- **MCP tokens**: `MCP_RESOURCE` (the MCP server's public URL, its `resource` identifier; empty by default), `MCP_READ_SCOPE` (default `mcp:read`) and `MCP_WRITE_SCOPE` (default `mcp:write`). A token with `MCP_RESOURCE` in `aud` is accepted only on `/mcp` and gets 401 on every other route, also when its `aud` contains `OIDC_AUDIENCE`; `/mcp` gives 401 to tokens without `MCP_RESOURCE` in `aud`. Scopes are read from the token only: the `scp` claim when it is a list of strings, otherwise the space-separated `scope` claim. `/mcp` requires `MCP_READ_SCOPE`, and an MCP tool call that asks for the write session (`get_db_transactional`, `CommittingSession`) also requires `MCP_WRITE_SCOPE`, checked before the session is opened. A write tool call missing either scope returns 403 with `WWW-Authenticate: Bearer error="insufficient_scope", scope="<read> <write>", resource_metadata="..."`; other requests without the read scope get 403 with `scope="<read>"`. A request without a bearer token gets 401 with `WWW-Authenticate: Bearer scope="<read> <write>", resource_metadata="..."` (no `error`); a token that fails verification gets 401 with `error="invalid_token"` added; if the signing keys cannot be fetched the response is 503. Authentication and scope checks on `/mcp` are done by the backend (`authenticate_mcp`, `require_mcp_scopes` in `app/core/auth/mcp.py`), reusing the user `AuthMiddleware` verified against `MCP_RESOURCE`; scope names and `OIDC_ENABLED` are read per request. `resource_metadata` is built from `MCP_RESOURCE` by inserting `/.well-known/oauth-protected-resource` between its host and path (RFC 9728 3.1), never from the request's host. Guest tokens get 403. With `MCP_RESOURCE` empty, `/mcp` returns 404 and nothing else changes. Startup fails when `MCP_RESOURCE` is not an http(s) URL without query, fragment and trailing `/`, equals `OIDC_AUDIENCE` or `KRATOS_HOOK_JWT_AUDIENCE`, or when a scope name is not a valid scope token or both names are equal. Docs: `docs/guides/auth.ko.md`, `docs/getting-started/configuration.ko.md`.
- **MCP server**: `POST /mcp` serves MCP over Streamable HTTP with the official MCP Python SDK's app (`mcp` 2.3, `Server.streamable_http_app`, run in the app lifespan) for the protocol only; authentication and scopes are checked by the backend before the SDK app, for protocol version 2026-07-28 and for earlier clients that use the `initialize` handshake. Each request is handled on its own (no session id, JSON responses); `GET` and `DELETE` return 405, an `Origin` header not in `CORS_ALLOWED_ORIGINS` returns 403, bodies over 4 MiB return 413, and the `Host` header is not checked. With `OIDC_ENABLED=false` tools run as the mock user without a token. Ten tools read and change the caller's schedules and todos: `list_schedules`, `get_schedule`, `create_schedule`, `update_schedule`, `delete_schedule`, `list_todos`, `get_todo`, `create_todo`, `update_todo`, `delete_todo`. Each tool validates its arguments and calls one REST route inside the backend (`list_schedules` → `GET /v1/schedules`, `delete_todo` → `DELETE /v1/todos/{todo_id}`, ...) as the user verified on `/mcp`, so authentication, the account check (deleted 401 `account_deleted`, deletion pending 423 `account_deletion_pending`, with `CONSENT_ENFORCED` consent pending 428 `consent_required`), validation, error responses and rate limits are those of the REST route; MCP calls do not create or update the display profile. Arguments take the REST query parameters, and the request body as `schedule`, `todo` or `changes`; an argument or body field that is not in the tool's `inputSchema` returns a 422 tool error without calling the REST route; results are the REST responses, and lists take `limit` (default 50, max 200) and `offset` and return `items`, `total` and `next_offset`. Tools on `GET` routes are read tools and read in a read-only session (READ ONLY transaction on PostgreSQL); the other tools need `MCP_WRITE_SCOPE`, checked before the tool runs (403 with the scope challenge) and again before the write session opens. Another user's schedule or todo gives the same error as a missing one. Tool errors are results with `isError: true` and `{"status_code", "detail"}` from the REST response (`detail`, or `message` for domain errors). `GET /.well-known/oauth-protected-resource/mcp` serves the Protected Resource Metadata (RFC 9728) without authentication: `resource` (`MCP_RESOURCE`), `authorization_servers` (`OIDC_ISSUER_URL`), `scopes_supported` and `bearer_methods_supported`. With `MCP_RESOURCE` empty both paths return 404. `/mcp` has a rate limit rule of 60 requests per minute, counted per user of the MCP token (`AuthMiddleware` verifies tokens on `/mcp` against `MCP_RESOURCE`). Docs: `docs/guides/mcp.ko.md`, `docs/deployment/production.ko.md`, `docs/development/rate-limit.ko.md`.

### Changed

- **Read-only read session on PostgreSQL**: the transactions of the read session (`get_db`) are opened `READ ONLY` on PostgreSQL, so a write or row lock through it fails in the database. Connections go back to the pool read-write. SQLite is unchanged.

### Changed

- **Auth server admin API settings renamed (breaking)**: `KRATOS_ADMIN_URL` → `HIPSTER_TIMER_AUTH_ADMIN_URL`, `KRATOS_ADMIN_CLIENT_ID` → `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_ID`, `KRATOS_ADMIN_CLIENT_SECRET` → `HIPSTER_TIMER_AUTH_ADMIN_CLIENT_SECRET`, `KRATOS_ADMIN_AUDIENCE` → `HIPSTER_TIMER_AUTH_ADMIN_AUDIENCE`. Values and behavior are unchanged. The old names are no longer read: as environment variables they are ignored, so admin API calls stay off until the new names are set; left in a `.env` file they stop startup. Configuration: `docs/getting-started/configuration.ko.md`.
- **OAuth2 sessions are revoked before account deletion (breaking)**: before an identity is deleted (account purge, unverified sign-up cleanup, guest discard), the backend calls `DELETE /admin/oauth2/auth/sessions/consent?subject=<id>&all=true` and then `DELETE /admin/oauth2/auth/sessions/login?subject=<id>` under `HIPSTER_TIMER_AUTH_ADMIN_URL`, with the same token as the other admin API requests. Both must return 204, or the identity is not deleted in that pass; account purge retries it on the next run. The authentication server must provide these two routes; without them (404) accounts are not deleted. Docs: `docs/guides/auth.ko.md`.

---

## [v2026.12.04-34ae170] - 2026-12-04

### Added

- **ML-DSA token signatures (RFC 9964)**: tokens signed with `ML-DSA-44`, `ML-DSA-65` or `ML-DSA-87` are verified with a JWKS key of `kty` `AKP` whose `kid` matches the token and whose `alg` equals the token's `alg`. The signature is checked over the JWS signing input with an empty context. An `AKP` key without `alg` or `pub`, or with a `pub` whose length does not match its `alg`, is left out of the key set and the other keys of the JWKS are still used; a `priv` member is ignored. Key lookup, refetch on an unknown `kid`, caching, claim checks and error responses are the same as for `RS256` and `ES256` tokens.
- **`OIDC_JWT_ALGORITHMS`**: the accepted token signature algorithms, comma-separated, from `RS256`, `RS384`, `RS512`, `ES256`, `ES384`, `ES512`, `ML-DSA-44`, `ML-DSA-65` and `ML-DSA-87`. The default `RS256,RS384,RS512,ES256,ES384,ES512` keeps the previous behavior; ML-DSA tokens are accepted only when their algorithm is listed. An empty list or any other name fails startup. Configuration: `docs/getting-started/configuration.ko.md`.

---

## [v2026.12.03-4150f0f] - 2026-12-03

### Added

- **Kratos admin API token**: `KRATOS_ADMIN_CLIENT_ID`, `KRATOS_ADMIN_CLIENT_SECRET` and `KRATOS_ADMIN_AUDIENCE`. When set, each Kratos admin API request carries `Authorization: Bearer` with a token obtained from the `token_endpoint` of the issuer's discovery document by the `client_credentials` grant (`client_secret_post`, with `audience`). The token is reused until 30 seconds before `expires_in` and dropped when the admin API returns 401. When no token can be obtained, the admin request is not sent and the call fails (guest creation returns 503). Setting any of the three requires all three and `OIDC_ISSUER_URL`, or startup fails. Left empty, admin requests carry no `Authorization` header. `KRATOS_ADMIN_URL` is the authentication server's `/identity/` URL (e.g. `https://auth.example.com/identity/`). Docs: `docs/guides/auth.ko.md`.
- **Public key refetch for an unknown `kid`**: a token whose `kid` is not among the cached keys makes the backend fetch the keys from `jwks_uri` once more; concurrent requests share that fetch, and the cached keys are replaced only when it succeeds. For 30 seconds after a successful refetch, an unknown `kid` is checked against the cached keys only (401). A failed refetch keeps the cached keys and returns 503 for that request.

### Changed

- **Kratos hooks take a bearer token (breaking)**: `POST /internal/kratos/hooks/login` and `POST /internal/kratos/hooks/settings/{profile,password,oidc}` accept only `Authorization: Bearer <JWT>`, an access token from the same issuer and signing keys as member tokens (`OIDC_ISSUER_URL` and the keys from its discovery document). A missing token or a wrong signature, issuer or expiry returns 401; an `aud` without `KRATOS_HOOK_JWT_AUDIENCE` or a `sub` not in `KRATOS_HOOK_JWT_SUBJECTS` (comma-separated) returns 403; these responses have no `messages` body. With `GUEST_ENABLED=false` the paths still return 404 without reading the token. A hook token is not a signed-in user on `/v1`, and member and guest tokens get 403 on the hook paths. Guide: `docs/guides/guest.ko.md`.
  - With `GUEST_ENABLED=true`, operators must now set `KRATOS_HOOK_JWT_AUDIENCE` (a value different from `OIDC_AUDIENCE`), `KRATOS_HOOK_JWT_SUBJECTS` (the id of the hook client on the authentication server), `OIDC_ISSUER_URL` and `OIDC_AUDIENCE`; otherwise startup fails. The authentication server must send that token on its hook requests.

### Removed

- **Shared hook key (breaking)**: `KRATOS_HOOK_API_KEY` and the `X-Kratos-Hook-Key` header are no longer read; a hook request with only that header gets 401. An environment variable of that name is ignored, but the key left in a `.env` file stops startup, so remove it there.
- **`/auth` proxy (breaking)**: `/auth/*` returns 404. Sign-in, sign-up, sessions and tokens are handled by the authentication server (https://onprem-hipster-timer.github.io/auth/), and clients get tokens from it directly. Removed with it: the proxy's checks and their responses (`invalid_request_body`, `invalid_identifier`, `address_not_accepted`, `invalid_request_url`, `settings_require_email_recovery`, 409 `guest_name_taken`, and `guest_verification_failed`/`guest_verification_unavailable` on `/auth`), the `/auth` submission rate limits (`AUTH_*` rules), the courier job run after `/auth` submissions, `KRATOS_PUBLIC_URL`, `KRATOS_COURIER_JOB`, and the `login` and `registration` account access log events. The backend checks Turnstile tokens only on `POST /v1/guests/lookup`, `POST /v1/guests` and `DELETE /v1/guests/me`; the Turnstile tokens of guest sign-in and renaming are checked by the authentication server. `GUEST_ENABLED=true` no longer requires `KRATOS_PUBLIC_URL`. Moving accounts from a Kratos run next to the backend: https://onprem-hipster-timer.github.io/auth/start/migration/.
- **Public keys served by the backend (breaking)**: `OIDC_JWKS`, `GET /auth/.well-known/jwks.json`, `GET /auth/.well-known/openid-configuration` and `scripts/gen_dev_jwks.py` are removed. Tokens are verified only with keys from `jwks_uri` of the issuer's discovery document (`OIDC_DISCOVERY_URL`, or `.well-known/openid-configuration` under `OIDC_ISSUER_URL`), so `OIDC_ISSUER_URL` must equal the `iss` of the authentication server's tokens. The realtime Worker's `JWKS_URL` is that `jwks_uri`.
- **Removed settings in `.env` (breaking)**: `OIDC_JWKS`, `KRATOS_PUBLIC_URL` or `KRATOS_COURIER_JOB` left in a `.env` file stops startup; environment variables of those names are ignored.
- **Local Kratos stack**: `dev/kratos/`, `compose.kratos.yaml` and `compose.kratos.guest.yaml` are removed, along with `docs/guides/auth-proxy.ko.md` and `docs/deployment/kratos-guest.ko.md`. The authentication server is installed from its own repository (https://onprem-hipster-timer.github.io/auth/start/install/).

---

## [v2026.12.02-109fe82] - 2026-12-02

### Added

- **Announcing the next terms**: `CONSENT_NEXT_VERSION` and `CONSENT_NEXT_EFFECTIVE_AT` (ISO-8601 with a time zone offset) announce the next terms version, with optional `CONSENT_NEXT_URL` (http(s) only), `CONSENT_NEXT_MESSAGE` (up to 1000 characters, passed through as written) and `CONSENT_NEXT_REQUIRES_RECONSENT` (default `true`). With `requires_reconsent`, the version members and guests must consent to switches from `CONSENT_VERSION` to `CONSENT_NEXT_VERSION` at the effective time without a redeploy: `consent_version` changes, consenting to the old version returns 409, and with `CONSENT_ENFORCED` users who consented only to the old version get 428 until they consent again (REST, GraphQL and guest routes). Before the effective time, consenting to the announced version returns 409. Without `requires_reconsent` nobody is blocked and `consent_version` stays. Without `CONSENT_NEXT_*` nothing changes. Setting only one of version and time, a time without a time zone or given as a number, the same version as `CONSENT_VERSION`, a URL that is not http(s) or contains whitespace or control characters, or a URL or message without a version fails startup; empty and whitespace-only values count as unset, and surrounding whitespace is removed from the version and URL. Configuration: `docs/getting-started/configuration.ko.md`.
- **`consent_notice` in profile and guest consent responses**: `GET /v1/users/me` and every response shaped like it, and `GET /v1/guests/me/consent`, return `consent_notice` (`version`, `effective_at` in UTC, `url`, `requires_reconsent`, `message`, `in_effect`, `seen_at`) while a next version is announced, and `null` otherwise. For members, `seen_at` is when they first saw the current notice content; it is always `null` for guests. Docs: `docs/api/rest-api.ko.md`, `docs/guides/guest.ko.md`.
- **Announcement record**: the first startup with an announcement stores its content and that time in `consent_announcement` (one row per version and content; migration `39038739a1ae`). Restarting or starting several instances with the same content keeps the first row; changing the content for the same version adds a row and keeps the earlier one.
- **Notice seen record**: `PUT /v1/users/me/consent-notice` with `{"version": "<consent_notice.version>"}` records when the member first saw the current announcement content in `consent_notice_seen` (one row per member, version and content digest, the same digest as `consent_announcement`; migration `322be7808d56`) and returns 204, after which the profile's `consent_notice.seen_at` is that time. Sending it again keeps the first time. When the operator changes the content for the same version, `seen_at` is `null` again and confirming again adds a row, keeping the earlier one; a version other than the announced one, or no announcement, returns 409 `ConsentNoticeVersionMismatchError`. Members who still have to consent can call it, and purging an account deletes its records.
- **Guest consent status**: `GET /v1/guests/me/consent` (guest JWT; no Turnstile token) returns `consent_version` (the version the guest must consent to now), `consent_required` (`true` until the guest consents to that version) and `consent_notice` (`seen_at` always `null`), with the same meaning as the fields of `GET /v1/users/me`. Guests that have not consented can call it; a guest whose guest row no longer exists gets 403 `GuestAccessDeniedError`, and member tokens get 403. Docs: `docs/guides/guest.ko.md`.

### Changed

- **Guests consent after signing in (breaking)**: guests follow the members' order: create the account, sign in, then read `GET /v1/guests/me/consent` and send `PUT /v1/guests/me/consent`. `POST /v1/guests` no longer takes `consent` and records no consent; a `consent` sent anyway is ignored like other unknown fields and no longer returns 422 or 409. `POST /v1/guests/lookup` returns only `handle` (`consent_version` and `consent_notice` are removed). With `CONSENT_ENFORCED`, a newly created guest gets 428 `ConsentRequiredError` on guest routes other than `GET`/`PUT /v1/guests/me/consent` and `DELETE /v1/guests/me` until it consents. Existing guests and their consent records are unchanged. Docs: `docs/guides/guest.ko.md`, `docs/api/rest-api.ko.md`.

---

## [v2026.11.18-2062a11] - 2026-11-18

### Changed

- **Hourly meeting rule counts meeting days**: an `hourly` meeting may have at most 7 meeting days (the dates from `start_date` to `end_date` minus `excluded_dates`); the period itself may be as long as the input limits allow. More meeting days are refused with 422 (`hourly meetings must have at most 7 meeting days`) on create, and on update when `mode`, `start_date`, `end_date` or `excluded_dates` changes.

---

## [v2026.11.17-888f3e5] - 2026-11-17

### Added

- **Usability analytics consent**: the consent body (`PUT /v1/users/me/consent`, `PUT /v1/guests/me/consent`, and `consent` of `POST /v1/guests`) takes an optional `analytics` item (`true` or `false`; left out or `null` means not chosen; any other value returns 422). It is stored on the consent record of that terms version (`consent.analytics`, `consent.analytics_updated_at`, migration `34f0c570658d`; existing records are `null`). Sending the same version again keeps the first consent record and changes only `analytics` and the time it was set; leaving it out, `null` or the stored value changes nothing. A new terms version starts from the `analytics` sent with the consent to it. `GET /v1/users/me` and every response shaped like it return `analytics_consent` (`true`, `false` or `null`) and `analytics_consent_updated_at` from the member's consent to the current terms version; both are `null` while `consent_required` is `true`. The value is deleted with the consent records when an account is purged or a guest is discarded. Docs: `docs/api/rest-api.ko.md`, `docs/guides/guest.ko.md`.
- **Importing a guest's entries into a member**: `POST /v1/meetings/{id}/guest-import` with a member JWT in `Authorization` and `{"guest_token": "<JWT of a guest of this meeting>"}` moves that guest's time slots to the member's participant and discards the guest, returning 200 with the member's participant and its time slots (the `GET /v1/meetings/{id}/availability` item shape; `timezone` query as on other meeting routes). The guest JWT is verified like a bearer token (signature, `iss`, `aud`, `exp`, `sub`); the backend never receives the guest's password, and the route takes no Turnstile token. Guide: `docs/guides/meeting.ko.md`.
  - The member's participant is created if needed, named after the member's profile display name (the guest's name when the profile has none or it breaks the participant name rules); an existing participant keeps its `id` and `display_name`. Slots of the same kind are unioned (overlapping or touching intervals become one); where a guest slot overlaps a member slot of the other kind, the member's answer is kept and the guest slot is trimmed. The result follows the overlap rule, and time neither side answered stays unanswered (nothing is filled in). The slot count limit is not applied, so the result may hold more slots than cells.
  - The guest row, its participant and time slots and its consent records are deleted and `GuestDiscarded` is emitted, after which the guest's token gets 403 on guest routes. All database changes (participant creation, merged slots, guest deletion) happen in one transaction that holds the guest row lock (`FOR UPDATE`); a failure at any step rolls everything back and leaves the guest usable. The Kratos identity is deleted after the commit; a failed deletion is logged and the response is still 200.
  - Guests of a `CLOSED` meeting are imported. A meeting whose guest period has ended discards the guest and answers 404 `GuestNotFoundError`, as does a guest that no longer exists (a repeated import included) or belongs to another meeting; the three responses are identical. A meeting the member cannot access returns 404 `MeetingNotFoundError` before the body is read. A `guest_token` that fails verification or is not a guest token returns 422 `GuestTokenInvalidError`; a missing or non-string `guest_token` returns 422 with `detail`. When another request is writing the same member's or guest's participant (a slot save or another import), the import changes nothing and returns 409 `GuestImportConflictError`. A guest token in `Authorization` gets 403, no token 401. With `GUEST_ENABLED=false` the route returns 404.
- **Guests in meetings**: meetings accept guests (`resource_type: "meeting"`, `resource_id` = meeting id). A meeting accepts guests (`OPEN`) while `allow_guests` is true, its visibility is `public`, its owner has not requested account deletion and its guest period has not ended. While `allow_guests` is off, the visibility is not `public` or the owner is dormant (`CLOSED`), its guests get 403 and are kept, and they can continue once the meeting accepts guests again. The guest period ends at 00:00 in the meeting's `timezone` on `end_date` + 31 days (30 days after `end_date` ends); from then on its guests get 403 and are discarded (`EXPIRED`). Deleting a meeting discards its guests after the deletion is committed; guests of meetings removed by an account purge are discarded by the same daily run (`MISSING`). Guide: `docs/guides/meeting.ko.md`.
  - `allow_guests` (default `false`) on `MeetingCreate`, `MeetingUpdate` and `MeetingRead`. `true` is accepted only while the meeting's visibility is `public`; otherwise the request returns 422 `InvalidMeetingError` and the meeting is unchanged. New meetings have no visibility setting, so `POST /v1/meetings` accepts only `false`. `null` in `PATCH` returns 422. Changing the visibility later keeps the value. Migration `a4c8e2f6b1d3`.
  - A guest of the meeting can call `GET /v1/meetings/{id}`, `GET /v1/meetings/{id}/result`, `GET /v1/meetings/{id}/availability`, `POST /v1/meetings/{id}/participate` and `PUT /v1/meetings/{id}/availability` with its guest JWT. Guests of other meetings, discarded guests, and guests while the meeting is not `OPEN` get 403 as on other guest routes; with `CONSENT_ENFORCED`, a guest that has not consented to the current version gets 428. Other meeting routes refuse guest tokens (403). Meeting routes take no Turnstile token.
  - A guest has one participant per meeting, whose `display_name` is the guest's name: `POST /v1/meetings/{id}/participate` returns 201 the first time and 200 with the same participant afterwards; the `display_name` sent is validated but not used. When the guest changes its name, the participant's `display_name` follows. A guest can set only its own participant's availability; another `participant_id` returns 404 `MeetingParticipantNotFoundError`. When a guest is discarded (self-deletion included), the database deletes its participant and time slots (`meeting_participant.guest_id` referencing `guest.id` with `ON DELETE CASCADE`, unique, never set together with `user_id`; migration `b5d9f3a7c2e4`).
- **Public meetings without signing in**: `GET /v1/meetings/{id}` and `GET /v1/meetings/{id}/result` answer requests without a token for meetings whose visibility is `public` and whose owner is not dormant. Other meetings return the same 404 `MeetingNotFoundError` as a missing meeting. Without a token, `GET /v1/meetings/{id}/availability`, `POST /v1/meetings/{id}/participate` and `PUT /v1/meetings/{id}/availability` return 401 whether or not the meeting exists. A request whose token fails verification gets 401 on these routes.
- **Removing meeting participants**: `DELETE /v1/meetings/{id}/participants/{participant_id}` lets the meeting owner remove a participant, their own included, and returns 200 `{"ok": true}`. The participant and its time slots are deleted, so `participant_count` and the grid counts drop; a removed member can participate again as a new participant. Removing a guest's participant discards that guest the way self-deletion does (guest row, consent records and Kratos identity; a failed identity deletion is logged), after which its token gets 403 on guest routes; this works whatever the meeting's guest state is. Other members get the same 404 `MeetingNotFoundError` as for a missing meeting, a participant that is not in that meeting gets 404 `MeetingParticipantNotFoundError`, guest tokens get 403 and requests without a token get 401.
- **Meeting answer mode**: meetings have `mode`, the way participants answer: `hourly` (dates and times within the daily range), `daily` (dates only; a whole day is one answer) or `weekly` (weekdays, recurring). It is required in `POST /v1/meetings` (breaking), returned in meeting responses and can be changed with `PATCH /v1/meetings/{id}`; `null` and other values return 422. Changing it keeps the stored dates and the participants' time slots. Each mode has rules, checked on creation (422 with `detail`) and on the result of an update (422 `InvalidMeetingError`, meeting unchanged): `hourly` spans at most 7 days (`end_date - start_date <= 6`); `daily` covers the whole day (`start_time` and `end_time` `00:00:00`); `weekly` spans exactly 7 days, has no `excluded_dates` and covers the whole day. `time_slot_minutes` and the stored time slots work the same in every mode. On an update the mode rules are checked only when it changes `mode`, `start_date`, `end_date`, `excluded_dates`, `start_time` or `end_time` (a value equal to the stored one is not a change); the other checks apply to every update. Migration `f10bc70bcb28` sets existing meetings to `weekly` when `start_time` is `00:00` and the period is 7 days, to `daily` when `start_time` is `00:00` otherwise, and to `hourly` otherwise; a stored meeting that does not meet its mode's rules accepts updates of `title`, `description`, `timezone`, `time_slot_minutes` and `allow_guests`, and refuses an update that changes one of the fields above until the result meets the rules.
- **Unavailable time slots**: each slot in `PUT /v1/meetings/{id}/availability` has `kind`, `available` (default) or `unavailable`, and slot responses of `PUT` and `GET /v1/meetings/{id}/availability` return it. In one request, an `available` slot and an `unavailable` slot must not overlap (touching is accepted); otherwise the request returns 422 with `detail` and the stored slots are unchanged. Slots of the same kind may overlap as before. The slot count limit counts both kinds. A participant's answer is exactly the slots sent: any mix of kinds is accepted, and time without a slot is unanswered and is not filled with either kind. `count` in `GET /v1/meetings/{id}/result` counts only `available` slots, and each cell has `unavailable_count`, the number of participants whose `unavailable` slots cover the whole cell, counted the same way. Migration `9d3b480a27c9` adds `meeting_time_slot.kind` (existing slots are `available`); its downgrade deletes `unavailable` slots.
- **Participant count and roles**: `GET /v1/meetings/{id}/result` returns `participant_count`, the number of participants excluding those of dormant members and including participants without time slots; it is the same for every caller. Participants in `POST /v1/meetings/{id}/participate` and `GET /v1/meetings/{id}/availability` responses have `is_owner` (the meeting owner's participant) and `is_guest` (a guest's participant).

### Changed

- **Terms version**: the default `CONSENT_VERSION` is `2026-11-19` (terms and privacy policy effective 2026-11-19), so members and guests are asked to accept them on their next use.
- **Guest password length**: `POST /v1/guests` requires a password of at least 4 characters, counted as Unicode code points after NFC normalisation; a shorter password returns 422 (`비밀번호는 4자 이상이어야 합니다`) and no guest or Kratos identity is created. The 72-byte UTF-8 maximum is unchanged. Login, lookup and existing guests are unchanged. Guide: `docs/guides/guest.ko.md`.
- **Guest whitespace-only password**: `POST /v1/guests` refuses a password made only of whitespace characters (the same whitespace as the guest name rules: Python whitespace and Unicode Zs, such as spaces, tabs, line breaks, NBSP and U+3000) with 422 (`비밀번호에는 공백이 아닌 문자가 있어야 합니다`), and no guest or Kratos identity is created. A password with any other character is accepted and stored as sent, without trimming. Login, lookup and existing guests are unchanged. Guide: `docs/guides/guest.ko.md`.
- **Meeting dates are the period minus excluded dates (breaking)**: `available_days` is removed from meeting requests and responses; a sent value is ignored. Meetings have `excluded_dates` (default `[]`): dates after `start_date` and before `end_date` that are not meeting days, so the first and last day are always meeting days. Dates on or outside the first and last day and duplicates return 422; the list is stored sorted. `PATCH /v1/meetings/{id}` checks the stored `excluded_dates` against a new period (422 `InvalidMeetingError` when one would no longer be inside it); `null` returns 422 and `[]` clears the list. Result cells and the slot count limit use the meeting dates. Migration `05f01afca5ea` fills `excluded_dates` with the dates in each period whose weekday is not in `available_days` and moves `start_date` and `end_date` to the first and last day whose weekday is; a meeting without such a day keeps its period and gets `[]`. Migration `88d59fb76aa6` drops `available_days`; its downgrade restores it from the weekdays of the meeting dates.
- **Meeting responses to guests and requests without a token**: `owner_id` of the meeting is `null` and `user_id` of every participant is `null`. `MeetingRead.owner_id` is nullable in the API schema. Responses to members are unchanged.

---

## [v2026.11.16-6e39e06] - 2026-11-16

### Added

- **Guest accounts (off by default)**: With `GUEST_ENABLED=true`, a guest is created with `POST /v1/guests` (no authentication; `resource_type`, `resource_id`, `name`, `password`, `consent`), which returns 201 with `guest_id`, `handle`, `resource_type` and `resource_id`. `POST /v1/guests/lookup` (no authentication; `resource_type`, `resource_id`, `name`) returns the `handle` of the guest with that name in that resource, or `"handle": null`, together with `consent_version`, the current `CONSENT_VERSION`. The client signs in with `handle` and the password through the Kratos login flow under `/auth` and gets JWTs through `/auth/sessions/whoami?tokenize_as=api`, like members. `DELETE /v1/guests/me` deletes the calling guest (204). With `GUEST_ENABLED=false` these endpoints return 404.
  - Names are unique within a resource (409 `GuestNameTakenError`) and may repeat across resources. A resource holds at most 100 guests (409 `GuestLimitReachedError`). A name is stored and compared in its canonical form: Unicode NFC, runs of whitespace collapsed to one space, trimmed, 1–50 characters; control, format, surrogate, private-use and unassigned characters are refused (422), which includes zero-width characters and U+200D emoji sequences. Comparison is case-sensitive. Passwords are normalized to NFC and must be non-empty and at most 72 bytes in UTF-8, with no other rule.
  - Every guest step requires a Cloudflare Turnstile token in the `X-Turnstile-Token` header (1–2048 characters): `POST /v1/guests/lookup`, `POST /v1/guests`, `DELETE /v1/guests/me`, `/auth` login submissions whose `identifier` (or `password_identifier`) is a guest handle (compared the way Kratos resolves identifiers: surrounding ASCII whitespace trimmed and lowercased), and `/auth` settings submissions from a guest session. A missing, rejected or already used token returns 403 (`GuestVerificationFailedError` on `/v1`, `guest_verification_failed` on `/auth`), and an unreachable verification endpoint returns 503 (`GuestServiceUnavailableError`, `guest_verification_unavailable`). Each token is accepted once: it is recorded before siteverify is called, and a recorded token is refused without calling siteverify, also when its first verification failed; with Cloudflare's testing secret keys tokens are not recorded. On `POST /v1/guests/lookup`, `POST /v1/guests` and `DELETE /v1/guests/me` the token is checked after the rate limit and before every other check and any Kratos call. On `/auth` it is checked after the rate limits, the body, identifier and query string rules and, for settings submissions, the session lookup, and before the submission is forwarded to Kratos. The token is not forwarded to Kratos. `TURNSTILE_SECRET_KEY` is required whenever `GUEST_ENABLED=true` (startup fails without it); `TURNSTILE_VERIFY_URL` overrides the verification endpoint. Only the secret and the token are sent to it. A login submission with more than one identifier or an unreadable body returns 400 `invalid_request_body`. Member logins need no token.
  - A resource that does not exist or does not accept guests returns 403 on both endpoints; Kratos being unreachable returns 503 on creation without leaving a guest behind. Lookup does not call Kratos.
  - Guests are Kratos identities of the `KRATOS_GUEST_SCHEMA_ID` schema (default `guest`) created through the admin API, with the login identifier `<guest_id>@guest.invalid` stored as an already verified address; guest JWTs carry no `email` claim. The backend stores the link between the identity and its resource and the canonical name (table `guest` with `UNIQUE (resource_type, resource_id, name)`, migration `f2b6d8a4c3e7`).
  - Resources register a guest host per resource type (`OPEN`, `CLOSED`, `EXPIRED`, `MISSING`); guests of `EXPIRED` or missing resources are deleted with their Kratos identity, and resources receive `GuestDiscarded` and `GuestRenamed` events. Such guests are deleted when they or their resource are next checked, and by the daily `POST /internal/accounts/purge` run whether or not guests are on, which reports the number it deleted as `guests_discarded`. Guests of `CLOSED` resources are kept. A failed Kratos identity deletion is logged and not retried.
  - Guide: `docs/guides/guest.ko.md`. Kratos, Turnstile and deployment settings: `docs/deployment/kratos-guest.ko.md`.
- **Kratos hook endpoints**: `POST /internal/kratos/hooks/login` and `POST /internal/kratos/hooks/settings/{profile,password,oidc}` answer Kratos web hooks only when `X-Kratos-Hook-Key` equals `KRATOS_HOOK_API_KEY` (401 otherwise) and only with `GUEST_ENABLED=true` (404 otherwise). The login hook decides only for guests: a guest may sign in while its guest row exists and its resource accepts it. Member login is unchanged by turning guests on: Kratos does not call the backend for members and `require_verified_address` handles them as before. A guest can change only its name, to a name already in canonical form that no other guest of the resource uses; an allowed change updates `guest.name`. The hook decisions do not call Kratos. Refusals use the Kratos message format (403).
- **Local Kratos with guests**: `docker compose -f compose.kratos.yaml -f compose.kratos.guest.yaml up -d` layers `dev/kratos/kratos.guest.yml` over `kratos.yml` (guest schema, a guest login web hook placed before `require_verified_address`, settings web hooks, admin API on `127.0.0.1:4434`). The backend additionally needs `TURNSTILE_SECRET_KEY`; Cloudflare's always-pass test key works locally.
- **Guest consent**: `POST /v1/guests` requires `consent`, shaped like the body of `PUT /v1/users/me/consent` (`version`, `age_over_14`, `terms`, `privacy`). A missing `consent` or an item that is missing or not `true` returns 422; a `version` other than the current `CONSENT_VERSION` returns 409 `ConsentVersionMismatchError`. The version is checked after the Turnstile token and before the resource, name and guest count checks, and no Kratos identity is created when it fails. The consent is stored in the same transaction as the guest row. `PUT /v1/guests/me/consent` (guest JWT; no Turnstile token) records the guest's consent with the same body as `PUT /v1/users/me/consent` and returns 204. A `version` other than the current `CONSENT_VERSION` returns 409 `ConsentVersionMismatchError`, and a guest whose guest row no longer exists gets 403. With `CONSENT_ENFORCED`, a guest that has not consented to the current version gets 428 `ConsentRequiredError` (`message: "consent_required"`) on guest routes other than `PUT /v1/guests/me/consent` and `DELETE /v1/guests/me`.

### Changed

- **Guest tokens are refused on member routes**: Authenticated REST routes, GraphQL and the timer WebSocket refuse tokens whose `schema_id` claim equals `KRATOS_GUEST_SCHEMA_ID` (403; the WebSocket closes with 1008), whether or not guests are on. Tokens without a `schema_id` claim are refused (401) on member and guest routes, whether or not guests are on (breaking): the token issuer must set `schema_id` for every identity before this version is deployed. The local Kratos claims mapper adds `schema_id` and works for identities without an `email` trait.
- **Guest name changes through `/auth`**: With `GUEST_ENABLED=true`, the proxy forwards `method: profile` settings submissions of guest sessions to Kratos once their Turnstile token passes, and answers 409 `guest_name_taken` without forwarding when another guest of the resource has that name. Other settings submissions are handled as before.
- **Rate limit on `/auth` submissions**: requests other than GET under `/auth/`, and GET requests to the login, registration, settings, verification and recovery submit paths, are limited to 60 per 60 seconds per client IP, for members and guests alike; each method is counted separately. Other GET requests are not counted. Login, registration, verification and recovery submissions are also limited to 5 per 60 seconds for the same identifier (login identifier or email, compared like guest handles, so spellings that Kratos resolves to the same identifier are counted together) from the same client IP, counted separately per submission path. Settings submissions other than GET are not counted by IP; once the proxy accepts the session they are limited to 10 per 60 seconds per identity. `POST /v1/guests` and `POST /v1/guests/lookup` are limited to 100 per 60 seconds per client IP each. These limits count by IP even when the request carries a token (`per_ip` on `RateLimitRule`), except the settings limit.
- **Query string on `/auth` verification and recovery submissions (breaking)**: the query string rule for the login, registration and settings submit paths now also applies to the verification and recovery submit paths: on requests of any method, GET included, the query string may only contain `flow` (the key is compared without regard to letter case). A GET to the verification path may also contain `code` once, as in the verification mail link. Any other key returns 400 `invalid_request_body` and the request is not forwarded.
- **Verification and recovery for guest addresses**: the `/auth` proxy answers 400 `address_not_accepted` to verification and recovery submissions whose `email` ends with `@guest.invalid` (compared like guest handles) and does not forward them, with or without `GUEST_ENABLED`. Submissions on these two paths with an unreadable body, or with `email` given more than once, return 400 `invalid_request_body`.
- **ASCII identifiers on `/auth` (breaking)**: login, registration, verification and recovery submissions other than GET whose identifier (`identifier` or `password_identifier`, `traits.email`, `email`) is a string containing any non-ASCII character get 400 `invalid_identifier` and are not forwarded to Kratos, in JSON and form bodies, with or without `GUEST_ENABLED`. Accounts whose address contains non-ASCII characters can no longer sign in, register, verify or recover through `/auth`. The refusal is counted by the per-IP `/auth` limit and not by the per-identifier limit, and comes before the query string rule and the guest Turnstile check. This rule does not refuse missing identifiers, identifiers that are not strings or identifiers given more than once.
- **Body representation of `/auth` submissions (breaking)**: login, registration, settings, verification and recovery submissions other than GET are forwarded to Kratos only in the representation the proxy reads, with or without `GUEST_ENABLED`: `Content-Type` `application/json` (parameters after `;` and letter case ignored) with a JSON object that has no duplicate keys (compared without regard to letter case, nested objects included), no top-level key containing `.`, and `traits`, when present, as an object; or `application/x-www-form-urlencoded` in UTF-8 with no key given more than once (compared without regard to letter case) and no `traits` field (`traits` values go in dotted fields such as `traits.email`). Any other body, including `multipart/form-data`, a missing `Content-Type`, JSON keys such as `"traits.email"` and `traits` sent as a string, returns 400 `invalid_request_body` and is not forwarded. The refusal is counted by the per-IP `/auth` limit and not by the per-identifier limit, and comes before the identifier ASCII rule. GET submissions, other `/auth` paths and the bytes of accepted bodies are unchanged.
- **`schema_id` claim values**: a token whose `schema_id` is not a non-empty string is refused like a token without the claim (401), whether or not guests are on.
- **Resources the caller cannot access answer 404 (breaking)**: a schedule, todo, timer or meeting that exists but that the caller may not access gets the same response as one that does not exist: 404 with `ScheduleNotFoundError`, `TodoNotFoundError`, `TimerNotFoundError` or `MeetingNotFoundError`, the same message and headers; only `error_id`, `timestamp` and `path` differ. This covers `GET /v1/schedules/{id}` (also with `instance_start`), `GET /v1/schedules/{id}/timers`, `GET /v1/schedules/{id}/timers/active`, `GET /v1/todos/{id}`, `GET /v1/todos/{id}/timers`, `GET /v1/todos/{id}/timers/active`, `GET /v1/timers/{id}`, `GET /v1/meetings/{id}`, `POST /v1/meetings/{id}/participate`, `GET` and `PUT /v1/meetings/{id}/availability` and `GET /v1/meetings/{id}/result`, for every level that denies access (private, friends, selected, allowed emails, blocked users, dormant owners). These answered 403 `AccessDeniedError` before; the class is removed.
  - `PUT /v1/meetings/{id}/availability` with another user's `participant_id` returns 404 `MeetingParticipantNotFoundError`, the same as an unknown participant (was 403).
  - `PUT`, `GET` and `DELETE /v1/visibility/{resource_type}/{resource_id}` on another user's resource return 404 `VisibilityNotFoundError`, the same as a missing resource (was 403).
  - Guest tokens still get 403 on these routes.
- **Consent records**: consents are stored in a `consent` table, one row per `sub` (Kratos identity id) and version, shared by members and guests; recording the same version again keeps the first row. The migration copies `user_profile.consent_version` and `consented_at` into it and drops the two columns; downgrading restores them from each subject's latest consent. Member endpoints and responses are unchanged. Consent rows are deleted when a member account is purged and when a guest is discarded. Recording a consent holds the member's profile row or the guest's guest row until it commits, so a consent recorded while the account is being purged or the guest discarded is deleted with it; `PUT /v1/users/me/consent` from a purged account gets the same 401 as its other requests.

### Fixed

- **`/auth` requests whose Kratos URL cannot be built**: a request under `/auth/` of any method whose URL to Kratos cannot be built (a control character in the path after percent-decoding or in the query string, or a URL longer than 65536 characters) returns 400 `invalid_request_url`, is not forwarded and is not counted against the `/auth` rate limits. These requests returned 500 before.
- **`KRATOS_PUBLIC_URL` with a path**: when `KRATOS_PUBLIC_URL` has a path (such as `http://kratos:4433/kratos`), `/auth` requests are forwarded below that path, and `..` in the request path does not leave it. Every `/auth` check (rate limits, the query string rule, login, settings, verification and recovery checks, guest Turnstile, access log) compares the request path below that path, so the checks apply the same with or without a path. Previously the checks compared the full path and did not apply when `KRATOS_PUBLIC_URL` had a path.
- **Deeply nested JSON bodies on `/auth` submissions**: a login, registration, settings, verification or recovery submission other than GET whose JSON body is nested too deeply to parse returns 400 `invalid_request_body` and is not forwarded. These requests returned 500 before.

---

## [v2026.11.15-da99ae8] - 2026-11-15

### Added

- **Reading one occurrence of a recurring schedule**: `GET /v1/schedules/{parent_id}?instance_start=<datetime>` returns that occurrence in the same shape as the instance in `GET /v1/schedules`: `parent_id` set to the recurring schedule, `instance_start` set to the occurrence's original start time, the occurrence's `start_time`/`end_time`, values from a modified occurrence, `recurrence_rule: null` and an `id` generated per response. The `instance_start` query parameter is the occurrence's original start time and matches within 1 minute, as in `PATCH`/`DELETE`; `timezone` only changes the response time zone. Returns 404 when the rule has no occurrence at that time (including before the first occurrence and after `recurrence_end`) or the occurrence was deleted, 400 (`RecurringScheduleError`) for a schedule that is not recurring, and the same status as `GET /v1/schedules/{schedule_id}` when the schedule is missing or not accessible. Shared recurring schedules can be read this way with `is_shared: true`. Without `instance_start` the endpoint returns the schedule itself, as before.
- **`instance_start` on recurring instances**: `ScheduleRead` has `instance_start`, the occurrence's original start time, on every recurring instance returned by `GET /v1/schedules` (own and shared), `GET /v1/schedules/{parent_id}?instance_start=...` and `PATCH /v1/schedules/{parent_id}?instance_start=...`; it is `null` for other schedules. It equals `start_time` unless the occurrence was moved, is converted by `timezone` like the other times, and can be sent back unchanged as the `instance_start` query parameter to read, update or delete that occurrence. Instance `id`s are generated per response and cannot be used to address an occurrence.

### Changed

- **Meeting time zone (breaking)**: meetings have a `timezone` field, an IANA time zone name such as `Asia/Seoul`. It is required in `POST /v1/meetings`, returned in meeting responses and can be changed with `PATCH /v1/meetings/{meeting_id}`; unknown names, UTC offset strings such as `+09:00` and `null` return 422. `start_date`, `end_date`, `available_days`, `start_time` and `end_time` are wall-clock values in that time zone. Migration `f3a39109a3ef` sets `timezone` to `UTC` for existing meetings.
- **Meeting end time is exclusive and `00:00` ends the day (breaking)**: a meeting's daily range is `[start_time, end_time)`, and `end_time` `00:00:00` means the next day's 00:00, so `start_time` `00:00:00` with `end_time` `00:00:00` covers the whole day. Any other `end_time` must be after `start_time`. `time_slot_minutes` and the time slot count limit use the daily range up to 24:00 for such meetings. Migration `5fdfd93be2c3` updates the `ck_meeting_time_range` check.
- **Availability is a list of UTC time intervals (breaking)**: in `PUT /v1/meetings/{meeting_id}/availability` a time slot is `{start_time, end_time}` with ISO 8601 date-times (UTC when no offset is given) and `end_time` after `start_time` (422 otherwise); `slot_date` is removed. Slots are stored exactly as sent, converted to UTC, without being checked against, split by or merged into the meeting's dates or grid; the count limit is unchanged. Slot responses of `PUT` and `GET /v1/meetings/{meeting_id}/availability` return date-times converted by the `timezone` query parameter, which `PUT` now accepts. Changing a meeting does not change its stored slots. Migration `911321f82154` converts existing slots to `slot_date` + time read as UTC.
- **Meeting result grid (breaking)**: `availability_grid` in `GET /v1/meetings/{meeting_id}/result` is a flat list of cells ordered by start, each `{start_time, end_time, count}` with date-times converted by the `timezone` query parameter. Cells are built in the meeting's time zone for each matching date from `start_time` to `end_time` in `time_slot_minutes` steps of elapsed time, so days with a daylight saving change have consecutive cells; the last cell of a day ends at the end of the daily range. A participant counts once in a cell when the union of their slots fully covers it. Previously the grid was grouped by date with `HH:MM` keys, and the last cell of a range ending at `23:59` could not be covered.

- **One participant per user in a meeting (breaking)**: `POST /v1/meetings/{meeting_id}/participate` returns 201 with a new participant the first time a user joins a meeting. When the same user sends it again, it returns 200 with the existing participant, keeping its `id`, `created_at` and time slots, and sets `display_name` to the new value. Concurrent requests from the same user also end with one participant. Migration `3f1fcd3dae5f` adds `UNIQUE (meeting_id, user_id)` to `meeting_participant`; before that it keeps the most recently created participant for each `(meeting_id, user_id)` and deletes the others together with their time slots. Participants without `user_id` are not affected. Previously every request created another participant, and the user was counted once per participant in `/availability` and `/result`.
- **Meeting input limits (breaking)**: `POST /v1/meetings` returns 422 unless `title` is 1–200 characters after trimming (stored trimmed), `description` is at most 2000 characters, `end_date` is no later than 3 calendar months after `start_date` (the last day of the month when that day does not exist), `available_days` has at least one day, and `time_slot_minutes` is 5–1440 and not longer than `end_time - start_time`. Previously an empty title, an empty `available_days`, any period length and any positive `time_slot_minutes` were accepted.
- **Participant display name limits (breaking)**: `display_name` in `POST /v1/meetings/{meeting_id}/participate` is trimmed and must be 1–50 characters without control characters (422 otherwise). Korean and emoji are allowed.
- **Time slot count limit (breaking)**: `PUT /v1/meetings/{meeting_id}/availability` returns 422 and keeps the stored slots when the request has more slots than the meeting has cells: the number of days in the period that match `available_days` × the daily range in minutes ÷ `time_slot_minutes`, rounded up. Slots are still not checked against the meeting's dates, times or grid, and slots outside them are stored but not counted in `/result`.

### Fixed

- **Shared recurring schedules in the schedule list**: `GET /v1/schedules` with `scope=shared` or `scope=all` expands shared recurring schedules into their occurrences within `start_date`–`end_date`, like the caller's own recurring schedules: deleted occurrences are left out, modified ones show the modified values, and each has `parent_id`, `is_shared: true` and the owner's `owner_id`. `tag_ids` and `group_ids` still apply only to the caller's own schedules. Recurring instances in the list and in instance responses now carry the owner's `owner_id`. Previously a shared recurring schedule appeared once, as the schedule itself, and only in ranges overlapping its first occurrence, and instances had `owner_id: null`.
- **Meeting updates are checked as a whole**: `PATCH /v1/meetings/{meeting_id}` applies the create limits to the stored meeting combined with the request and returns 422 without changing the meeting when the result breaks them, for example `start_time` at or after the stored `end_time`, or `end_date` before the stored `start_date`. Previously such requests failed with 500.

---

## [v2026.11.15-ea415eb] - 2026-11-15

### Changed

- **Query string on `/auth` submissions (breaking)**: on requests of any method, GET included, to the login, registration and settings submit paths, the query string may only contain `flow` (the key is compared without regard to letter case); any other key returns 400 `invalid_request_body` and the request is not forwarded. Other `/auth/*` requests keep their query string.

---

## [v2026.11.14-27a3ef9] - 2026-11-14

### Fixed

- **Allowed emails and domains ignore letter case**: for the `allowed_emails` visibility level, emails and domains are compared without regard to letter case, on both the allow list and the viewer's verified email, so `Alice@Partner.com` matches `alice@partner.com` and `Company.com` matches `user@company.com`. Domains still match exactly apart from case (`sub.example.com` does not match `example.com`). `PUT /v1/visibility/{resource_type}/{resource_id}` stores `allowed_emails` and `allowed_domains` trimmed and lower-cased, keeping one entry where values become equal, and responses return them in that form. Migration `aeb221d93ba3` converts stored entries the same way.

---

## [v2026.11.13-541f2db] - 2026-11-13

### Added

- **Todo groups**: `POST /v1/todos/groups` (201), `GET /v1/todos/groups`, `GET /v1/todos/groups/{group_id}`, `PATCH /v1/todos/groups/{group_id}` and `DELETE /v1/todos/groups/{group_id}` manage the groups that hold Todos (`id`, `name`, `color`, `description`, `is_default`, `created_at`, `updated_at`). Each user has one default group (`is_default: true`, named `기본` with color `#2196F3`), created by the server when it is first needed; `GET /v1/todos/groups` creates it if missing and commits before responding, so the returned `id` can be used right away. The list shows the default group first, then the other groups by name. `is_default` is read-only. The default group can be renamed or recolored but not deleted (409); deleting another group moves its Todos to the default group, keeping their parent-child links. Another user's group returns 404. `POST /v1/todos/groups` is limited to 30 requests per 60 seconds, separately from the `/v1/todos/*` rule. Purging an account deletes its todo groups.
- **Moving a Todo to another todo group**: `PATCH /v1/todos/{todo_id}` with a different `todo_group_id` moves the Todo together with all its descendants, keeping the tree shape. If the Todo's parent stays in the old group, the Todo becomes a root Todo in the new group. A `parent_id` sent in the same request is checked against the new group (400 if that parent is not in it). `todo_group_id: null` is ignored. Previously changing `tag_group_id` moved only that Todo and kept its parent and child links across groups.

### Changed

- **Todos belong to todo groups (breaking)**: Todos have `todo_group_id` instead of `tag_group_id` in `POST /v1/todos`, `PATCH /v1/todos/{todo_id}` and Todo responses. In `POST /v1/todos` it is optional: without it the Todo goes to the caller's default group, and a `tag_group_id` in the body is ignored. A child Todo must be in its parent's todo group (400). The `GET /v1/todos` filter `group_ids` is renamed to `todo_group_ids`; `group_ids` is no longer read. Migrations `c1d5e9a3f7b2` and `d4a8b2c6e1f9` copy every tag group that has Todos to a todo group with the same `id`, name, color and description and move its Todos there. Each Todo ends up in a group owned by its own owner (a new group with the same name, color and description is created where needed), and Todos whose parent is in another group become root Todos. Previously Todos belonged to a tag group through a required `tag_group_id`.
- **Todo stats by todo group (breaking)**: `GET /v1/todos/stats` takes `todo_group_id` instead of `group_id` and returns it as `todo_group_id`. `by_tag` counts the Todos' tags from every tag group. Previously `group_id` selected a tag group and also limited `by_tag` to that group's tags.
- **Todo group when creating a Todo from a schedule (breaking)**: `create_todo_options.todo_group_id` in `POST /v1/schedules` and the `todo_group_id` query parameter of `POST /v1/schedules/{schedule_id}/todo` replace `tag_group_id` and are optional; without them the Todo goes to the default group. Previously `tag_group_id` was required.
- **Deleting a group keeps its Todos**: `DELETE /v1/tags/groups/{group_id}` deletes the tag group and its tags, which also removes those tags from Todos, schedules and timers, and leaves the Todos in place. `DELETE /v1/todos/groups/{group_id}` moves the group's Todos to the default group. Previously deleting a tag group also deleted its Todos together with their projected schedules, unlinked those Todos' timers and cleared `tag_group_id` on schedules.

### Removed

- **`tag_group_id` on schedules and Todos (breaking)**: `POST /v1/schedules`, `PATCH /v1/schedules/{schedule_id}` and schedule responses no longer have `tag_group_id`; a value sent in a request is ignored. Todos use `todo_group_id` instead (see Changed). Migration `e7f3a9c5b1d8` drops `schedule.tag_group_id`, and `d4a8b2c6e1f9` drops `todo.tag_group_id`.

### Fixed

- **Todo group ownership is checked**: creating a Todo (`POST /v1/todos`), moving one (`PATCH /v1/todos/{todo_id}`) and creating one from a schedule (`create_todo_options` in `POST /v1/schedules`, `POST /v1/schedules/{schedule_id}/todo`) return 404 when `todo_group_id` is not one of the caller's todo groups, and change nothing; with `create_todo_options` the schedule is not created either.

---

## [v2026.11.13-dc73273] - 2026-11-13

### Fixed

- **GraphQL requests close their database session**: every request to `/v1/graphql` closes its database session when the request ends, including requests that do not run the `calendar` resolver (such as `{ __typename }` or introspection) and requests rejected during parsing or validation.

---

## [v2026.11.11-e2c26af] - 2026-11-11

### Changed

- **Mail job is requested before the `/auth/*` response**: after a sign-up, verification or recovery code request, or settings submit succeeds, the backend requests a run of `KRATOS_COURIER_JOB` and responds once the run is accepted. The job itself skips a run while another courier is sending and requeues mail stuck in processing. `COURIER_REQUEUE_JOB` is no longer read.

---

## [v2026.11.10-8cb773e] - 2026-11-10

### Fixed

- **Concurrent `POST /v1/schedules/{schedule_id}/todo` creates one Todo**: when two requests create a Todo from the same schedule at the same time, one creates and links the Todo and the other gets the same 400 as for an already linked schedule. Previously both succeeded, and the first Todo was left `SCHEDULED` with no projected schedule.
- **No deadlock between a Todo and its projected schedule**: changing a Todo's deadline (`PATCH /v1/todos/{todo_id}`) while its projected schedule's time is changed (`PATCH /v1/schedules/{schedule_id}`) or the schedule is deleted no longer fails one request with a PostgreSQL deadlock. Both requests complete one after the other, and when the schedule remains, its start time matches the Todo's deadline.
- **No deadlock between finishing a timer and its Todo**: stopping or cancelling a timer (`POST /v1/timers/{timer_id}/stop`, `/cancel`) while its linked Todo is set to `DONE` or `CANCELLED` (`PATCH /v1/todos/{todo_id}`) no longer fails one request with a PostgreSQL deadlock. The requests run one after the other; if the Todo change goes first, it finishes the timer and the stop or cancel gets the usual 400 for a timer that is no longer running. Two requests that stop or cancel the same timer at once are handled the same way; previously both could succeed, and the second overwrote the first.

---

## [v2026.11.10-a4dbac3] - 2026-11-10

### Added

- **Timer expiry**: a RUNNING timer expires at `started_at + (allocated_duration - elapsed_time)`. Reads (`GET /v1/timers`, `/v1/timers/active`, `/v1/timers/{id}` and timers embedded in schedule and Todo responses) show an expired timer as `PAUSED` with `elapsed_time = allocated_duration`, `paused_at` at the expiry instant and an `expire` entry in `pause_history`, without writing the row. The next command on the timer (`pause`, `stop`, `cancel`, a successful `PATCH`) and changes that reach the timer from its Todo or schedule (applying a Todo status, deleting the Todo or schedule with `linked_timer_policy=unlink`) store that state first and send `timer.updated` with `action: expire` before their own event; no event is sent at the expiry instant. A `resume` that returns 400 and a `PATCH` that returns 422 store nothing and send no event. `pause` on an expired timer returns 200, `resume` returns 400 until `allocated_duration` is extended, and `stop`/`cancel` finish with `elapsed_time = allocated_duration`. Status filters still match the stored status, so an expired timer not yet stored is matched by `status=RUNNING`.
- **Extending a timer**: `PATCH /v1/timers/{timer_id}` accepts `allocated_duration`. It must be greater than the time used so far (the stored `elapsed_time` plus the running segment while the timer runs), otherwise 422 (`AllocatedDurationTooShortError`). An expired timer can be resumed after it is extended.
- **Maximum `allocated_duration`**: `POST /v1/timers` and `PATCH /v1/timers/{timer_id}` reject an `allocated_duration` above 2147483647 with a 422 validation error.

### Changed

- **`elapsed_time` is capped at `allocated_duration`**: `pause`, `stop` and completing a timer through its Todo no longer add running time beyond the allocated duration.
- **Client rule for timer state**: the realtime and timer guides now tell clients to apply a timer value only when its `updated_at` is newer than the held one; on an equal `updated_at` the value with the longer `pause_history` wins and equal lengths keep the held value, except that the response to the client's own command is applied (a `PATCH` such as extending `allocated_duration` may add no `pause_history` entry). A timer seen as COMPLETED or CANCELLED is never made active again by a later value.
- **Active timers over their allocation**: a migration raises `allocated_duration` to `elapsed_time` for RUNNING and PAUSED timers whose `elapsed_time` exceeds it. COMPLETED and CANCELLED timers keep their values, so finished timers can still have `elapsed_time` greater than `allocated_duration`. The migration's downgrade does not restore the previous values.

---

## [v2026.11.08-099ab9f] - 2026-11-08

### Fixed

- **Datetime columns created as `timestamptz`**: databases bootstrapped with `create_all` while model datetime fields were plain `datetime` got `TIMESTAMP WITH TIME ZONE` columns, so PostgreSQL returned timezone-aware values and arithmetic with naive UTC datetimes failed with 500 (`can't subtract offset-naive and offset-aware datetimes`) on timer pause, stop and cancel and in schedule duration calculations. A migration converts these columns to `TIMESTAMP WITHOUT TIME ZONE`, keeping the same UTC instant; columns that are already naive are left as they are.
- **Alembic accepts `%` in `DATABASE_URL`**: percent-encoded characters in the URL (for example `options=-c%20timezone=...` or an encoded password) no longer break `alembic` with a configparser interpolation error.
- **Migration-only changes are deployed**: a `main` push that changes only `alembic/`, `alembic.ini` or `scripts/docker-entrypoint.sh` now builds the image and starts a deploy. Previously the image build ran only for `app/`, `requirements.txt` and `Dockerfile` changes, so such migrations were not deployed until another change was merged.

### Changed

- **Database migrations need approval**: the Cloud Run deploy compares the commit of the running `api` image with the new image's commit. When `alembic/` or `alembic.ini` changed between them (or either commit is unknown), the `migrate` job waits for approval through the `database-migration` environment before running `app-migrate`, and `api` is updated only after it succeeds. Without changes the deploy skips the migration and updates `api` directly. The deploy stops if that environment has no required reviewers. Previously every deploy ran `app-migrate` automatically.

---

## [v2026.11.07-f65a7fe] - 2026-11-07

### Added

- **Timer cancel command**: `POST /v1/timers/{timer_id}/cancel` (RUNNING or PAUSED → CANCELLED) takes the same query parameters as `stop` and sends `timer.updated` with `action: cancel`. Cancelling a timer that is not running or paused returns 400. The running segment is not added to `elapsed_time`.

### Changed

- **Timer completion and Todo status (breaking)**: completing a timer (`stop`) sets its linked Todo to `DONE` and cancelling sets it to `CANCELLED`; a Todo that is already `DONE` or `CANCELLED` is left as is. When a Todo's status changes (`PATCH /v1/todos/{id}`, including the automatic `UNSCHEDULED`↔`SCHEDULED` change when a deadline is set or removed, and removing a projected schedule from the schedule side), its running and paused timers follow: `DONE` completes them (the running segment is added, `timer.updated` with `action: stop`), `CANCELLED` cancels them (`action: cancel`), and `UNSCHEDULED`/`SCHEDULED` leaves them running and only bumps `updated_at` (`action: update`). When completing or cancelling a timer finishes its Todo, the Todo's other running and paused timers are completed or cancelled too. `stop` and `cancel` responses with `include_todo=true` show the new Todo status. Previously timer and Todo status were independent.
- **One `update` event per timer per transaction**: when one request produces several `timer.updated` events with `action: update` for the same timer, only the last one (the latest state) is sent.

---

## [v2026.11.07-c7b2408] - 2026-11-07

### Fixed

- **CORS exposes `Date`**: responses to allowed origins send `Access-Control-Expose-Headers: Date`, so browser clients can read the server time from the `Date` header of REST responses.
- **`/v1/ws/timers` authentication failures close with `1008`**: when the token is missing or invalid, the server completes the handshake (echoing the `authorization.bearer.*` subprotocol) and then closes with `1008` and a reason. Previously it rejected the handshake with HTTP 403, which browsers report as `1006`, so clients did not know to refresh the token.
- **`/v1/ws/timers` rate-limit rejections close with `4029`**: the server completes the handshake before closing, so browsers see `4029` instead of `1006`.

---

## [v2026.11.07-acb5673] - 2026-11-07

### Added

- **`linked_timer_policy` (breaking)**: Deleting a Todo (`DELETE /v1/todos/{id}`) or a Schedule (`DELETE /v1/schedules/{id}`) that has linked timers now requires `linked_timer_policy` — `delete` (remove the timers and their visibility settings, sending `timer.deleted`) or `unlink` (clear `todo_id`/`schedule_id`; the timer stays as an independent timer, keeps running if it was running, and `timer.updated` with `action: update` is sent). There is no server default; omitting it while linked timers exist returns `422`. When deleting the last instance of a recurring series removes the series, an omitted policy means `unlink`. Projected schedules removed from the Todo side (clearing a deadline, or deleting a Todo with `linked_schedule_policy=delete`) unlink their timers' `schedule_id` without asking and send `timer.updated`; timers also linked to the deleted Todo follow its `linked_timer_policy`, with one event per timer. Deleting a tag group unlinks the timers of the Todos it deletes. Previously all of these links were set to `null` with no realtime event.

---

## [v2026.11.06-039b759] - 2026-11-06

### Added

- **Realtime timer delivery**: committed timer changes are delivered to the owner's other devices and to the friends the timer's visibility allows (`FRIENDS`/`PUBLIC`: all friends, `SELECTED_FRIENDS`: allow-listed friends; nobody else for `PRIVATE`, `ALLOWED_EMAILS` or timers without a visibility row). `REALTIME_BACKEND=inprocess` (default) delivers over this process's `/v1/ws/timers` sockets; `REALTIME_BACKEND=cloudflare` pushes to the realtime Worker (`POST REALTIME_PUSH_URL` with `Authorization: Bearer REALTIME_PUSH_SECRET`, users split into batches of 40, one retry on connection errors and 5xx, about 2 seconds per event, failures logged as `realtime_push_failed`). In production, the `cloudflare` mode fails startup without the URL or secret. See `docs/development/realtime-adapter.ko.md`.
- **Realtime message envelope**: `{id, type, from_user, timestamp, payload: {action, actor_name, timer}}` with `timer.created` (`start`), `timer.updated` (`pause`, `resume`, `stop`, `cancel`, `update`) and `timer.deleted` (`delete`, `timer: null` plus `timer_id`). Times are UTC in the same format as REST responses (`2026-11-06T10:30:00+0000`), so the same timer state has the same `updated_at` in an event and in a REST response; `elapsed_time` is the stored value.
- **OIDC discovery and JWKS**: `GET /auth/.well-known/jwks.json` serves `OIDC_JWKS` and `GET /auth/.well-known/openid-configuration` a minimal discovery document, so services outside the backend can verify Kratos JWTs. Both send `Cache-Control: public, max-age=3600`, return 404 when `OIDC_JWKS` is empty, and also answer under `/auth//.well-known/...`. Startup now fails if `OIDC_JWKS` contains private (`d`) or symmetric keys.
- **Timer REST commands**: `POST /v1/timers` (201), `PATCH /v1/timers/{timer_id}/pause`, `PATCH /v1/timers/{timer_id}/resume` and `POST /v1/timers/{timer_id}/stop`, taking the same `include_schedule`, `include_todo`, `tag_include_mode` and `timezone` query parameters as the read endpoints. Invalid transitions return 400.

### Changed

- **Timer writes commit before the response**: timer create, pause, resume, stop, update and delete commit and hand off their realtime events before the response is sent, so a read made right after the response sees the change.
- **`/v1/ws/timers` is receive-only**: on connect the server sends `{"id", "type": "connected", "from_user": null, "timestamp", "payload": {}}` and afterwards only timer events. The only client message is the text `ping`, answered with `pong`; anything else is ignored. Clients reload timers over REST after every connect and reconnect. The `timezone` query parameter is no longer read (events are always UTC), and every server message now carries an `id` and a UTC-aware `timestamp`.
- **WebSocket Playground** (development only) shows incoming messages and sends `ping`.

### Removed

- **WebSocket timer commands**: the `timer.create`, `timer.pause`, `timer.resume`, `timer.stop` and `timer.sync` messages, the `timer.sync_result` sent on connect, `error` messages, and `timer.friend_activity`, which went to every online friend regardless of the timer's visibility. Use the REST commands; friends now receive the timer events their visibility allows. `GET /ws-playground/schema` is gone as well.
- **WebSocket message rate limit** and its `WS_MESSAGE_WINDOW`/`WS_MESSAGE_MAX` settings (the connection limit stays). Remove these keys from `.env` files, where unknown keys fail settings validation; environment variables are ignored.

### Fixed

- **Timer `pause_history` timezone in REST**: the `timezone` query parameter now also converts `pause_history[].at` in REST timer responses, like the other timer timestamps.
- **Timer reads no longer write**: timer read endpoints (`GET /v1/timers`, `/v1/timers/active`, `/v1/timers/{timer_id}`, and the schedule and todo timer lists and active timer) added the running segment to `elapsed_time` on the session's object, and the request's transaction committed it. Each read inflated the stored `elapsed_time` and bumped `updated_at`, even when a friend read a shared timer, and clients that add `now - started_at` themselves counted the segment twice. Reads now return the stored `elapsed_time`; pause and stop still add the running segment.

---

## [v2026.11.04-71e4266] - 2026-11-04

### Fixed

- **Naive UTC datetime columns**: sqlmodel 0.0.48 maps plain `datetime` fields to a timezone-aware column type that rejects naive values, so every insert with `created_at` failed with 500. Table model datetime fields (`TimestampMixin` and 14 model fields) are now annotated with Pydantic `NaiveDatetime`, which keeps `TIMESTAMP WITHOUT TIME ZONE` and the existing UTC naive storage. A model test fails if any table column becomes timezone-aware again.

---

## [v2026.11.04-42359ab] - 2026-11-04

### Security

- **Social sign-up email**: the `/auth` proxy drops `traits.email` from social (OIDC) login and registration submissions, so social accounts only use the email the provider verified. Submissions whose `method` can't be read unambiguously (duplicate keys, also keys that differ only in case) are rejected with 400.

---

## [v2026.11.04-5b27507] - 2026-11-04

### Added

- **Cloud Run auto deploy**: `.github/workflows/deploy.yml` deploys every successful `main` image build to Cloud Run through Workload Identity Federation (no keys). The image is pinned by digest, the `app-migrate` job runs first, then the `api` service is updated. A manual run takes a version tag for redeploys and rollbacks. The workflow is skipped until the repository variables `GCP_PROJECT_ID`, `GCP_REGION`, `GCP_DEPLOY_WIF_PROVIDER` and `GCP_DEPLOYER_SA` are set. Images are now also tagged `sha-<commit sha>`.

---

## [v2026.07.21-c825e27] - 2026-07-21

### Added

- **In-process Domain Event + Message Bus**: Cross-domain write propagation now flows through a session-scoped event queue (`app/shared/uow.py`) and a central handler registry with a queue-based drain loop (`app/shared/messagebus.py`) — same session/transaction, no external broker. Handlers run before response assembly so auto-created resources appear immediately; a handler failure rolls back the whole transaction. Cascade loops are stopped by per-chain `event_key` dedupe plus a `MAX_DISPATCH_DEPTH` bound. `get_db_transactional` now commits via `commit_with_events` (safety-net drain) and clears the event queue at rollback boundaries. Known limitation: the WebSocket per-message commit path does **not** yet drain events — WS-reachable code must not emit domain events until the WS transaction boundary is aligned ([#49](https://github.com/onprem-hipster-timer/backend/issues/49)). ([#54](https://github.com/onprem-hipster-timer/backend/issues/54))
- **`linked_schedule_policy` (breaking)**: Clearing a Todo's deadline (`PATCH` with `"deadline": null`) and deleting a Todo (`DELETE /v1/todos/{id}`) now require an explicit `linked_schedule_policy` **when linked schedules exist** — `delete` (remove the projected Schedule + its visibility settings) or `unlink` (detach `source_todo_id`; the Schedule survives as a regular schedule with its notes/tags/sharing intact). There is deliberately **no server default**; omitting it while a link exists returns `422`. Todos without a linked schedule may omit the parameter. ([#61](https://github.com/onprem-hipster-timer/backend/issues/61))
- **`source_todo_policy` (breaking)**: The symmetric policy for the Schedule side. Deleting a source-linked Schedule (`DELETE /v1/schedules/{id}`) and converting one to a recurring series (`PATCH` setting `recurrence_rule`) now require `source_todo_policy` — `clear_deadline` (also remove the Todo's deadline) or `keep_deadline` (keep it; only the linkage flag resets). A deadline projection cannot become a recurring series, so conversion **auto-detaches the link** before applying; the internal auto-delete path (recurring series exhausted) uses `keep_deadline` since no client can be asked. No server default; omitting it on a linked schedule returns `422`.
- **`status` is a linkage flag (breaking)**: `UNSCHEDULED`/`SCHEDULED` are derived from whether a linked schedule exists — auto-computed when omitted, and an explicit value that contradicts the actual linkage state returns `422` (no lying flags; reopen a `DONE` todo by sending the value matching its linkage). Only `DONE`/`CANCELLED` are user-owned states. A frontend migration guide was added to `docs/guides/todo.ko.md`.

### Changed

- **`source_todo_id` rejected on public Schedule writes (breaking)**: `POST /v1/schedules` and `PATCH /v1/schedules/{id}` return `422` if the payload carries `source_todo_id` (it remains present in read responses). The link lifecycle is managed exclusively by the dedicated flows (deadline projection, `create_todo_options`, `POST /v1/schedules/{id}/todo`, `linked_schedule_policy`/`source_todo_policy`). This closes two invariant holes: a client could previously attach a second Schedule to a Todo (only the first projection was moved on deadline changes, leaving stale duplicates) or detach a projection via generic PATCH (leaving the Todo `SCHEDULED` with zero linked schedules). "Exactly one projection per Todo" is now also enforced at the database level via a partial unique index on `schedule.source_todo_id` (migration `c4d7e8f1a2b3`). ([#55](https://github.com/onprem-hipster-timer/backend/issues/55))
- **Schedule→Todo back-propagation (reverse direction)**: Moving a projected Schedule (one with `source_todo_id`) now back-propagates its `start_time` to the source Todo's `deadline`, resolving the one-way-sync gap of [#44](https://github.com/onprem-hipster-timer/backend/issues/44). Guards: changes originating from the Todo side are not re-propagated (origin guard). Deleting a projected Schedule keeps the Todo and handles its deadline per the client's `source_todo_policy`, resetting the linkage flag unless the Todo is in a terminal state. `create_todo_options` / `POST /v1/schedules/{id}/todo` now flow through `ScheduleCreatedWithTodoOption` handled on the Todo side (low-level creation, so the new Todo's deadline cannot re-trigger a second Schedule). The recurring-series auto-delete path (all instances exhausted) now also emits the deletion event and cleans up visibility rows, which it previously skipped. ([#55](https://github.com/onprem-hipster-timer/backend/issues/55), [#44](https://github.com/onprem-hipster-timer/backend/issues/44))
- **Todo→Schedule sync moved to domain events, and corrected**: The inline `TodoService`→`ScheduleService` calls were replaced by `TodoDeadlineSet/Changed/Removed`, `TodoContentChanged`, `TodoTagsChanged`, and `TodoDeleted` events handled in `app/domain/schedule/event_handlers.py` (owner-invariant checked, low-level ops, no visibility copying). Field-ownership rules (`docs/development/domain-events.ko.md` §5.1) fixed several long-standing sync gaps:
  - Renaming a Todo (title/description) now updates the projected Schedule — previously never propagated.
  - Changing a deadline moves only the projection's start; a user-adjusted duration is preserved (previously forced back to 1 hour).
  - Changing a deadline when the projection is missing recreates it (previously a silent no-op).
  - `status` now reflects projection existence as a linkage flag (`SCHEDULED` ⇔ linked schedule exists; `DONE`/`CANCELLED` are never overridden) — consistent across both creation paths.
  - Exactly one linked projection per Todo is maintained. ([#55](https://github.com/onprem-hipster-timer/backend/issues/55), [#61](https://github.com/onprem-hipster-timer/backend/issues/61))

---

## [v2026.06.15-552ec57] - 2026-06-15

### Added

- **Per-request timezone for Todo responses**: The Todo endpoints (`POST`/`GET`/`PATCH /v1/todos`, `GET /v1/todos/{id}`) gained an optional `timezone` query parameter (e.g. `Asia/Seoul`, `+09:00`, `UTC`), matching the existing Schedule/Timer behavior. `TodoRead.to_timezone` converts the UTC-naive `deadline`/`created_at` (and nested schedules) to the requested timezone; when omitted, values are returned in UTC.

### Fixed

- **Holiday sync timezone crash**: The holiday sync batch failed when updating `holiday_hashes.updated_at`, because a timezone-*aware* `datetime.now(timezone.utc)` was assigned to a `TIMESTAMP WITHOUT TIME ZONE` (naive) column, raising `TypeError: can't subtract offset-naive and offset-aware datetimes` / `asyncpg.exceptions.DataError` during autoflush. `save_holidays` now stores the hash timestamp as UTC-naive. Holiday dates ingested from the KASI (천문연구원) API — whose `locdate` values carry no timezone — are now explicitly assigned KST (`Asia/Seoul`) at the receiving DTO (`HolidayItem.to_utc_naive_range`) before being normalized to UTC-naive. ([#41](https://github.com/onprem-hipster-timer/backend/issues/41))
- **Holiday insert `NotNullViolationError` on `created_at`/`updated_at`**: `HolidayModel` lost its `TimestampMixin` during an earlier model-relocation refactor, so inserts into `holidays` omitted `created_at`/`updated_at`. Because the `holidays` table is created via `create_all` (not Alembic) and existing deployments already had those columns as `NOT NULL` from when the mixin was present, new rows were rejected with `asyncpg.exceptions.NotNullViolationError` — surfaced once the #41 fix let the sync proceed to the holiday insert. `TimestampMixin` was restored on `HolidayModel`, so timestamps are populated as UTC-naive. ([#41](https://github.com/onprem-hipster-timer/backend/issues/41))
- **Todo deadline timezone (same bug class as #41)**: `TodoCreate`/`TodoUpdate.deadline` lacked the UTC-normalization validator that the Schedule/Timer DTOs already had, so a client-supplied timezone-aware `deadline` was written directly to the naive `todo.deadline` column — the same `asyncpg.DataError` class as #41 on PostgreSQL. Both DTOs now run `ensure_utc_naive` on `deadline`, converting aware datetimes to UTC-naive before storage. A timezone-handling guide was added at `docs/development/timezone.ko.md`. ([#41](https://github.com/onprem-hipster-timer/backend/issues/41))

---

## [v2026.06.15-53559c3] - 2026-06-15

### Added

- **Friend display info**: Friend list and pending-request responses now carry the counterparty's display info so a UI can show *who* a request/friend is. `FriendRead` gained `display_name`/`avatar_url`, and `PendingRequestRead` gained `requester_display_name`/`requester_avatar_url`. A new `GET /v1/users/me` returns the caller's profile and a shareable `friend_code`. Display info is sourced **only** from standard OIDC claims (`name`→`display_name`, `picture`→`avatar_url`) of each user's own validated access token via just-in-time provisioning into a new `user_profile` table — no UserInfo/Admin-API calls, so the backend stays provider-agnostic. JIT sync runs on every authenticated endpoint, so any active user is addressable even if they never open the social UI. The WebSocket `timer.friend_activity` payload also gained `display_name`. ([#20](https://github.com/onprem-hipster-timer/backend/issues/20))
- **Friend requests by code or email**: `POST /v1/friends/requests` takes **exactly one** of `{ "friend_code": "<value>" }` or `{ "email": "<value>" }` (sending both fields, neither field, `null`, or a malformed email returns `422`):
  - **friend code**: resolved against a stored CSPRNG-generated URL-safe token (`secrets.token_urlsafe(32)`) that is not derived from the OIDC `sub`. An unknown code returns `404`.
  - **email** (format-validated): matched against the stored normalized `verified_email`, populated only when the token's `email_verified` is true. To prevent account enumeration the endpoint **always returns `202 {"ok": true}`** regardless of whether the email matched, was your own, was a duplicate, or was blocked. Rate-limited tighter than other writes (20/min).
  Verified email is stored only for friend-request matching and is not returned through search, lists, or API responses. There is deliberately **no user-search/directory endpoint**. ([#20](https://github.com/onprem-hipster-timer/backend/issues/20))

### Changed

- **Friend request body**: `POST /v1/friends/requests` now accepts an explicit `{ "email" }` or `{ "friend_code" }` (exactly one, validated) instead of `{ "addressee_id": "<sub>" }` — an OIDC `sub` could never be obtained by a client. ([#20](https://github.com/onprem-hipster-timer/backend/issues/20))

### Security

- **Holiday API over HTTPS**: The default `HOLIDAY_API_BASE_URL` was changed from `http://apis.data.go.kr/...` to `https://apis.data.go.kr/...`, so Korea Astronomy and Space Science Institute (Public Data Portal) holiday lookups — which carry the `HOLIDAY_API_SERVICE_KEY` — are no longer transmitted in cleartext. **All released versions up to and including `v2026.06.12-cfa3200` ship the `http://` default.** Operators running those tags should inject the HTTPS address directly through the `HOLIDAY_API_BASE_URL` environment variable until they upgrade to a build containing this change:

  ```bash
  HOLIDAY_API_BASE_URL=https://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService
  ```

---

## [v2026.06.12-cfa3200] - 2026-06-12

### Changed

- **`authlib.jose` → `joserfc` migration**: OIDC JWT verification in `app/core/auth.py` was migrated off the deprecated `authlib.jose` module (deprecated since Authlib 1.7.0, slated for removal in Authlib 2.0.0) to the standalone `joserfc` package, which Authlib already pulls in transitively. JWKS loading (`KeySet.import_key_set`), decoding + claim validation (`jwt.decode` + `JWTClaimsRegistry`), and error handling (`joserfc.errors.JoseError`) were ported with no behavioral change to token verification. Signature verification is now restricted to asymmetric algorithms (`RS256/384/512`, `ES256/384/512`), preventing the `alg` confusion / `none` attacks that Authlib's unrestricted default allowed. `authlib` was dropped from `requirements.in` (and the lockfiles) in favor of a direct `joserfc` dependency. ([#34](https://github.com/onprem-hipster-timer/backend/issues/34), [#37](https://github.com/onprem-hipster-timer/backend/pull/37))

---

## [v2026.06.09-30c31db] - 2026-06-09

### Fixed

- **Cross-platform lockfile (Windows installability)**: `uvloop` (a `uvicorn[standard]` transitive dependency with no Windows wheel) was pinned without an environment marker, so `pip install -r requirements.txt` failed on Windows with `uvloop does not support Windows`. `uvloop` is now declared directly in `requirements.in` with a `; sys_platform != 'win32'` marker, which pip-compile preserves in the lockfile and Dependabot retains across regenerations (it reads but never rewrites `requirements.in`). Linux/production installs are unchanged. Verified: fresh Windows venv install succeeds (uvloop skipped); Linux test suite still passes (824 tests).

---

## [v2026.06.09-91639bf] - 2026-06-09

### Changed

- **Strict `Content-Type` checking for JSON requests**: As part of the FastAPI dependency upgrade (0.132+, via [#29](https://github.com/onprem-hipster-timer/backend/pull/29)), requests carrying a JSON body must include a `Content-Type: application/json` header. A missing header now returns `422 Unprocessable Entity`, and an incorrect media type returns `415 Unsupported Media Type`; bodyless requests (`GET`, `DELETE`) are unaffected. The previous lenient behavior can be restored with `FastAPI(strict_content_type=False)`. Documented in the API Overview (Korean and English).

---

## [v2026.03.31-41a4f1d] - 2026-03-31

### Added

- **WebSocket close code specification**: Documented close codes (`1000`, `1008`, `1011`, `4029`) in both Korean and English WebSocket API docs with reconnection guidance per code. Updated reconnection example to block retry on `1008` (auth failure). ([#15](https://github.com/onprem-hipster-timer/backend/issues/15), [#18](https://github.com/onprem-hipster-timer/backend/pull/18))

---

## [v2026.03.09-2c3b92f] - 2026-03-09

### Added

- **`UpdateMixin.apply_update` for ORM models**: Added a generic partial-update method to `UpdateMixin` (inherited by all models via `UUIDBase`). Accepts a dict (from `model_dump()`) and applies values to model columns with built-in safeguards.
  - **Protected fields**: Primary keys (auto-detected via SQLAlchemy mapper), `TimestampMixin` fields (`created_at`, `updated_at` — derived from `TimestampMixin.__annotations__`), and `owner_id` are always excluded from updates.
  - **Nullable safety**: Setting `None` on a non-nullable column is silently skipped; nullable columns accept `None` normally. Nullable status is correctly resolved via `ColumnProperty.columns[0].nullable`.
  - **Custom exclusion**: Callers can pass `exclude=["field"]` to protect additional fields per use case.

### Changed

- **Centralized Visibility API controller**: Extracted visibility management from each domain (Schedule, Timer, Todo, Meeting) into a dedicated `/v1/visibility/{resource_type}/{resource_id}` endpoint with `PUT`/`GET`/`DELETE` operations.
  - **Breaking change**: `visibility` field removed from all Create/Update DTOs. Clients must set visibility via a separate `PUT /v1/visibility/{type}/{id}` call after resource creation.
- **MISSING sentinel for Update DTOs**: Replaced `Optional[T] = None` + `model_dump(exclude_unset=True)` pattern with `pydantic.experimental.missing_sentinel.MISSING` across all Update DTOs (`TodoUpdate`, `ScheduleUpdate`, `TagGroupUpdate`, `TagUpdate`, `TimerUpdate`, `MeetingUpdate`).
  - Fields now use `T | None = MISSING` for explicit 3-way semantics: MISSING (not sent, keep current), `None` (clear value), value (set value).
  - Removed all `model_dump(exclude_unset=True)` calls from CRUD and Service layers; `model_dump()` now automatically excludes MISSING fields.
  - Fixed `validate_time_order` to use `isinstance` checks, preventing `TypeError` when cross-field validators receive MISSING sentinel values.

---

## [v2026.03.05-6194559] - 2026-03-05

### Added

- **Automated versioning and release pipeline**: Merging to `main` now automatically generates a CalVer tag (`v{YYYY}.{MM}.{DD}-{SHORT_HASH}`), builds and pushes the Docker image, updates this CHANGELOG, and creates a GitHub Release.
- **License and liability notice in `/health`**: The health check response now includes AGPL-3.0 license notice and infrastructure liability disclaimer.

### Changed

- **Production information hardening**: `/health` no longer exposes `version` or `environment` fields in production environments.

---

## [v2026.03.04-d027c48] - 2026-03-04

### Changed

- **Meeting result availability grid structure** (`d027c48`): Changed `availability_grid` response from a nested map (`Map<date, Map<time, count>>`) to a typed array grouped by date (`List[AvailabilityDateGroup]`). Improves type safety and eliminates `additionalProperties` in OpenAPI schema.
  - **Breaking change**: Clients consuming `GET /v1/meetings/{id}/result` must update their parsing logic.
  - Before: `{ "2024-02-01": { "09:00": 1 } }`
  - After: `[{ "date": "2024-02-01", "slots": [{ "time": "09:00", "count": 1 }] }]`

---

## [v2026.03.03-5609ccd] - 2026-03-03

### Removed

- **`TagGroup.is_todo_group` field** (`5609ccd`): Removed unused boolean flag from `TagGroup` model, DTOs, and database schema. The field had no business logic enforcing it and was only referenced in a one-time migration script.
  - **Breaking change**: `is_todo_group` field is no longer present in `TagGroup` API responses.

---

## [v2026.02.23-e582adc] - 2026-02-23

### Fixed

- **TimerService elapsed time calculation** (`e582adc`): Fixed incorrect accumulation of elapsed time during pause/resume cycles. Refactored to use a dedicated method and added tests for pause/resume cycles.
- **Upgrade notice**: Patches before `2026.02.23-e582adc` contain the above bug. **Upgrade to `2026.02.23-e582adc` or later is recommended.**

---

## [v2026.01.30] - 2026-01-30

### Added

#### Core Features
- **Schedule Management**
  - CRUD operations for schedules
  - RRULE-based recurring schedule support
  - Exception date handling for recurring schedules
  - Virtual instance expansion for date range queries
  - Timezone support (KST, UTC, custom offsets)

- **Timer Sessions**
  - Timer creation linked to Schedule or Todo
  - Pause/Resume/Stop state management
  - Elapsed time tracking
  - WebSocket real-time synchronization
  - Pause history tracking

- **Todo Management**
  - Hierarchical tree structure (unlimited depth)
  - Circular reference prevention
  - Ancestor inclusion in filtered queries
  - Automatic Schedule creation from deadline
  - Statistics API (count by tag)

- **Tag System**
  - TagGroup for logical categorization
  - Custom colors (#RRGGBB format)
  - Tag assignment to Schedule, Timer, Todo
  - Unique tag names within group

- **Holiday Integration**
  - Korea Astronomy and Space Science Institute API integration
  - Background synchronization on startup

#### Social Features
- **Friendship**
  - Request/Accept/Reject workflow
  - Bidirectional unique constraint
  - Block functionality
  - Friend list and request list APIs

- **Visibility Control**
  - 5-level visibility (PRIVATE, FRIENDS, SELECTED_FRIENDS, ALLOWED_EMAILS, PUBLIC)
  - Resource-specific settings (Schedule, Timer, Todo, Meeting)
  - AllowList for selected friends
  - AllowEmail for email/domain-based access

- **Meeting (Schedule Coordination)**
  - Meeting creation with date range and time slots
  - Participant registration via shared link
  - Available time slot selection
  - Common availability query

#### API
- REST API with OpenAPI/Swagger documentation
- GraphQL API with Strawberry (Apollo Sandbox)
- WebSocket API for real-time timer sync

#### Authentication & Security
- OIDC authentication support
- JWT token validation with JWKS caching
- Rate limiting (HTTP and WebSocket)
- Cloudflare and trusted proxy support
- CORS configuration

#### Infrastructure
- SQLite (development) and PostgreSQL (production) support
- Alembic database migrations
- Docker and Docker Compose support
- Multi-platform builds (amd64, arm64)
- GitHub Actions CI/CD
- MkDocs documentation site

### Database Migrations

| Migration | Description |
|-----------|-------------|
| `ee97307fb363` | Initial schema (Schedule, Timer, Todo, Tag) |
| `d8eaba7f881e` | Add tag_group_id to Schedule |
| `341423c03b1a` | Make tag_group_id required for Todos |
| `9b9bdc029ff3` | Add Todo model, update Schedule model |
| `1f4bc4f1de04` | Change Todo parent FK to SET NULL |
| `cf7d6e2ef7a7` | Add owner_id to all models |
| `62a5cb5aae21` | Add todo_id to Timer, make schedule optional |
| `a1b2c3d4e5f6` | Add Friendship and Visibility tables |
| `b2c3d4e5f6a7` | Add Friendship bidirectional unique constraint |
| `c3d4e5f6a7b8` | Add pause history to Timer |
| `d4e5f6a7b8c9` | Change Timer status to UPPERCASE |
| `e5f6a7b8c9d0` | Add VisibilityAllowEmail and Meeting tables |

---

## Version History Format

### Types of Changes

- **Added**: New features
- **Changed**: Changes in existing functionality
- **Deprecated**: Soon-to-be removed features
- **Removed**: Removed features
- **Fixed**: Bug fixes
- **Security**: Security vulnerability fixes

---

[Unreleased]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.29-9bacb9d...HEAD
[v2026.12.29-9bacb9d]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.29-a9ffdc8...v2026.12.29-9bacb9d
[v2026.12.29-a9ffdc8]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.29-fd8ec53...v2026.12.29-a9ffdc8
[v2026.12.29-fd8ec53]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.23-3c9e353...v2026.12.29-fd8ec53
[v2026.12.23-3c9e353]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.22-fd8d0e9...v2026.12.23-3c9e353
[v2026.12.22-fd8d0e9]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.17-483e9cd...v2026.12.22-fd8d0e9
[v2026.12.17-483e9cd]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.11-791f89d...v2026.12.17-483e9cd
[v2026.12.11-791f89d]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.11-3a20b58...v2026.12.11-791f89d
[v2026.12.11-3a20b58]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.11-0a77825...v2026.12.11-3a20b58
[v2026.12.11-0a77825]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.11-5a2ad69...v2026.12.11-0a77825
[v2026.12.11-5a2ad69]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.06-f101bd2...v2026.12.11-5a2ad69
[v2026.12.06-f101bd2]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.04-34ae170...v2026.12.06-f101bd2
[v2026.12.04-34ae170]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.03-4150f0f...v2026.12.04-34ae170
[v2026.12.03-4150f0f]: https://github.com/onprem-hipster-timer/backend/compare/v2026.12.02-109fe82...v2026.12.03-4150f0f
[v2026.12.02-109fe82]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.18-2062a11...v2026.12.02-109fe82
[v2026.11.18-2062a11]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.17-888f3e5...v2026.11.18-2062a11
[v2026.11.17-888f3e5]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.16-6e39e06...v2026.11.17-888f3e5
[v2026.11.16-6e39e06]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.15-da99ae8...v2026.11.16-6e39e06
[v2026.11.15-da99ae8]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.15-ea415eb...v2026.11.15-da99ae8
[v2026.11.15-ea415eb]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.14-27a3ef9...v2026.11.15-ea415eb
[v2026.11.14-27a3ef9]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.13-541f2db...v2026.11.14-27a3ef9
[v2026.11.13-541f2db]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.13-dc73273...v2026.11.13-541f2db
[v2026.11.13-dc73273]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.11-e2c26af...v2026.11.13-dc73273
[v2026.11.11-e2c26af]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.10-8cb773e...v2026.11.11-e2c26af
[v2026.11.10-8cb773e]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.10-a4dbac3...v2026.11.10-8cb773e
[v2026.11.10-a4dbac3]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.08-099ab9f...v2026.11.10-a4dbac3
[v2026.11.08-099ab9f]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.07-f65a7fe...v2026.11.08-099ab9f
[v2026.11.07-f65a7fe]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.07-c7b2408...v2026.11.07-f65a7fe
[v2026.11.07-c7b2408]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.07-acb5673...v2026.11.07-c7b2408
[v2026.11.07-acb5673]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.06-039b759...v2026.11.07-acb5673
[v2026.11.06-039b759]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.04-71e4266...v2026.11.06-039b759
[v2026.11.04-71e4266]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.04-42359ab...v2026.11.04-71e4266
[v2026.11.04-42359ab]: https://github.com/onprem-hipster-timer/backend/compare/v2026.11.04-5b27507...v2026.11.04-42359ab
[v2026.11.04-5b27507]: https://github.com/onprem-hipster-timer/backend/compare/v2026.07.21-c825e27...v2026.11.04-5b27507
[v2026.07.21-c825e27]: https://github.com/onprem-hipster-timer/backend/compare/v2026.06.15-552ec57...v2026.07.21-c825e27
[v2026.06.15-552ec57]: https://github.com/onprem-hipster-timer/backend/compare/v2026.06.15-53559c3...v2026.06.15-552ec57
[v2026.06.15-53559c3]: https://github.com/onprem-hipster-timer/backend/compare/v2026.06.12-cfa3200...v2026.06.15-53559c3
[v2026.06.12-cfa3200]: https://github.com/onprem-hipster-timer/backend/compare/v2026.06.09-30c31db...v2026.06.12-cfa3200
[v2026.06.09-30c31db]: https://github.com/onprem-hipster-timer/backend/compare/v2026.06.09-91639bf...v2026.06.09-30c31db
[v2026.06.09-91639bf]: https://github.com/onprem-hipster-timer/backend/compare/v2026.03.31-41a4f1d...v2026.06.09-91639bf
[v2026.03.31-41a4f1d]: https://github.com/onprem-hipster-timer/backend/compare/v2026.03.09-2c3b92f...v2026.03.31-41a4f1d
[v2026.03.09-2c3b92f]: https://github.com/onprem-hipster-timer/backend/compare/v2026.03.05-6194559...v2026.03.09-2c3b92f
[v2026.03.05-6194559]: https://github.com/onprem-hipster-timer/backend/compare/v2026.03.04-d027c48...v2026.03.05-6194559
[v2026.03.04-d027c48]: https://github.com/onprem-hipster-timer/backend/compare/v2026.03.03-5609ccd...v2026.03.04-d027c48
[v2026.03.03-5609ccd]: https://github.com/onprem-hipster-timer/backend/compare/v2026.02.23-e582adc...v2026.03.03-5609ccd
[v2026.02.23-e582adc]: https://github.com/onprem-hipster-timer/backend/compare/v2026.01.30...v2026.02.23-e582adc
[v2026.01.30]: https://github.com/onprem-hipster-timer/backend/releases/tag/v2026.01.30
