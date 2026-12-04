# NotesMCP for Android — product and technical specification

Status: draft 2 for review. Nothing here is built. Draft 1 was read from the repository; draft 2 checks every server fact against a real seeded server (see section 0). Anything still unproven is marked **unconfirmed**. Revisions are listed in the changelog at the end.

**Evidence notation.** The probe evidence lives outside this repository in `D:\dev\contract-probe\` (not tracked):
- `[SC §n]` = `server-contract.md` section n; `[R#n]` = `RISKS.md` item n; `[F:name]` = `fixtures/name.json` (real captured responses);
- `[P]` = re-probed for draft 2 on 2026-11-14 against `start-test-server.sh 18892 --fresh` (`NOTESMCP_REQUIRE_AUTH=1`, server code at commit `fc566ea`).

---

## 0. Verified server facts (what the app can rely on)

Everything here was observed on the wire. DTOs for the main screens are **hand-written from `fixtures/`** (the OpenAPI document has no response schema for them, see 0.8).

### 0.1 Transport
- Base path `/api/v1`, JSON in and out. Creates return **200**, never 201. Ids are 26-character ULIDs; change-log ids are integers. [SC §1]
- A trailing slash answers `307` to the slash-less URL. Gzip is used when `Accept-Encoding: gzip` is sent. [SC §1]
- **Do not follow redirects** on API calls: `/api/v1/settings/*` without a browser session answers `303` to an HTML login page. [SC §3C, R#19f]
- No cookie, CSRF token or `X-Requested-With` is needed for a Bearer client; the CSRF check only exists for loopback callers that send a `Cookie`. [SC §9 C8]

### 0.2 Authentication
| Header | Result |
|---|---|
| `Authorization: Bearer nmcp_<prefix>.<secret>` | accepted (the app sends this) |
| `X-NotesMCP-API-Key: <token>` | accepted, equivalent |
| `Authorization: Token …` or HTTP Basic | `401 invalid_api_key` |
| both headers, `Authorization` non-empty | `Authorization` wins |

Source: [SC §2]. Loopback callers (including a phone behind `adb reverse`) are trusted **without a key** unless the server runs with `NOTESMCP_REQUIRE_AUTH=1`; a key that is sent is still checked. [R#1, SC §9 C8] See 5.4.

### 0.3 Health and identity
| Call | Key | Answer |
|---|---|---|
| `GET /health` (outside `/api`) | none | `200 {"status":"ok"}`; not rate limited; says nothing about which server it is [F:health_root, P] |
| `GET /api/v1/health` | required | `{"status":"ready","database":"ok","sources":{},"not_configured":[]}` (`sources` lists remote sources only); without a key `401 missing_api_key` [F:health_api, P] |
| `GET /openapi.json` | none | OpenAPI 3.1, `info.title: "NotesMCP"`, `info.version: "0.1.0"` (static); about 280 KB, so not used at connect [SC §1, P] |

There is no server-version endpoint. [R#17]

### 0.4 Scopes and who may do what
Scopes are `read < write < admin`. A scope failure is `403 insufficient_scope` with `details.needed` / `details.actual`. [F:error_403_scope]

| Needs | Endpoints (verified) |
|---|---|
| write | `POST items`, `items/{id}/done`, `PATCH items/{id}`, (priority, pin, plan and repeat are fields of that edit), `projects/manage`, `tags/manage`, `saved-views`, `inbox/changes/{id}/accept`, `revert`, `DELETE attachments/{id}` [SC §2] |
| **admin** | `POST archive/delete`, `archive/empty`, `sources/sync`, `agents/rules`, `GET agents/thread` [SC §2, P] |
| nothing (server bug) | `POST inbox/changes/accept-all` accepted for a read key: `200 {"accepted": 8}` [R#3, P]. Fix in progress (section 12.4). |

Notes: a body that fails validation is answered `422` **before** the scope check (a write key posting `{}` to `archive/empty` got 422, not 403) [P], so the app cannot probe its scope by sending empty writes. Every API key is treated as an **agent** today: its changes go to the Inbox for review and show `is_agent: true` in Activity [R#2, P]. Fix in progress (key kinds, section 12.4).

### 0.5 Rate limit
- **600 requests per 60 s sliding window per API key** on `/api/v1/*` (keyless callers are bucketed by address). Verified: 600 accepted, request 601 refused; another key was unaffected; `/health` stayed 200. [SC §5, P]
- Every limited response carries `x-ratelimit-limit: 600`, `x-ratelimit-remaining`, `x-ratelimit-reset` (seconds). [P]
- The refusal is **not JSON**: [F:error_429, P]
  ```
  HTTP/1.1 429 Too Many Requests
  content-type: text/plain
  retry-after: 15
  x-ratelimit-remaining: 0

  Too Many Requests
  ```
- Tighter per-route limits a client could meet: `sources/sync` 10/min (admin only). [SC §5]
- Static files (dashboard assets) no longer count toward the limit; the API limit is unchanged. Live-update (SSE) streams free their slot within 2 s of a disconnect; the app holds none open.

### 0.6 Body versus query parameters
A route reads a JSON body only for parameters it declares as body fields; everything else is a **query parameter, even on POST**, and unknown body fields are **silently ignored**. [SC §1]
- `queries/find-items` and `queries/search` take **query parameters only**. A JSON body `{"is_task":false,"compact":true,"limit":2}` returned 32 items, 26 of them tasks; search with a body answered `422` `loc: ["query","text"]`. [R#4, P]
- Query values must be URL-encoded. A raw `+` in `due_after=2026-11-14T00:00:00+05:30` answered **`500 Internal Server Error`** in draft 2's probe (the contract recorded "0 items"; either way it is wrong); `%2B05:30` or `Z` works. [SC §4, P]
- `POST items` ignores `due`, `due_at`, `priority`, `parent_id`; `POST projects/create` ignores `idempotency_key` (until feat/idempotency). [SC §1, P]

### 0.7 Data conventions
- **Timestamps.** `created_at`, `updated_at`, `done_at`, change `at` are UTC with microseconds (`"2026-11-13T18:23:37.456926+00:00"`). `due_at` and `snoozed_until` keep **the offset the client sent** (`"2026-11-08T17:00:00+05:30"`). Parse everything as an offset date-time. [SC §1, R#7]
- **"Today" is the UTC day** on the current server: at 00:25 IST on 14 Nov `today/view.date` was `"2026-11-13"`. [R#6, P] Decision (section 12.5): the server gets a configurable time zone.
- **Status rule:** `done`; else `overdue` if due before the start of today; else `waiting` if it has open blockers; else `open`; `placeholder` for provider placeholders. `days_overdue` is also set on done items; ignore it when done. [SC §1, F:tasks_view_include_done]
- **Tags.** Item objects carry `tag_ids` only. Tag **names** come only from task rows (`tasks/view`, `today/view`, `projects/{id}/view`: `"tags": ["backend"]`), from `items/{id}` and `items/{id}/view` (`tag_names`), and from `export`. `tags/list` has names without ids. `queries/search` and `queries/get-items` return `"tag_ids": []` even for tagged items. [R#12, SC §1, P]
- **`compact=true`** cuts bodies to 280 characters and sets `body_truncated`; without it, list calls return whole bodies (a 7 MiB body was accepted). Always send `compact=true` for lists. [SC §4, R#19e]
- Limits: request body 8 MiB (`413`), attachment 5 MiB decoded (`422`). [SC §3]

### 0.8 OpenAPI
`GET /openapi.json` lists 131 `/api/v1` paths with accurate request parameters (`in: query` versus body), but routes that return a plain dict have **no response schema** (`"200": {"description": "Successful Response"}`): `nav/counts`, `today/view`, `tasks/view`, `items/{id}/view`, `inbox/changes`, `activity/feed` and others. [R#18, F:openapi] So: request builders may be checked against OpenAPI in CI; **response DTOs are hand-written** and tested against the fixtures.

### 0.9 Error shapes
Three shapes exist; the client accepts all three (mapping in Appendix D). [R#13, SC §3]

```json
// A. domain error: code, message, details (always an object)
{"code": "insufficient_scope", "message": "this key has scope 'write' but the operation needs 'admin'",
 "details": {"needed": "admin", "actual": "write"}}
{"code": "validation", "message": "title: must not be empty", "details": {"field": "title", "reason": "must not be empty"}}
// Input limits answered this way (422): titles and project names at most 200 characters, tag names at most 100,
// at most 50 tags per write, and a wrong JSON type (a number for a title). The app shows "field: reason".
// gate 401: code and message only, no details, no x-request-id
{"code": "missing_api_key", "message": "Provide Authorization: Bearer nmcp_<prefix>.<secret> or X-NotesMCP-API-Key header."}
{"code": "invalid_api_key", "message": "Token is invalid or revoked."}
// B. framework error: detail and status_code, no code
{"detail": [{"loc": ["query", "text"], "msg": "field required", "type": "missing"}], "status_code": 422}
{"detail": "Not Found", "status_code": 404}
// C. 429: text/plain "Too Many Requests" with Retry-After (0.5)
```

A revoked key and a wrong key are indistinguishable (`401 invalid_api_key`). A `404` with `code: "not_found"` means the thing is gone; a `404` with `detail` means the server has no such route (older server). [SC §3]

---

## 1. Summary

A lightweight native Android app that does what the NotesMCP web UI does, against the user's own NotesMCP server.

- **Thin client.** The server keeps doing the syncing (GitHub, Notion, Azure DevOps, Todoist, files), search indexing, dependency logic and the MCP surface. The app never talks to those providers.
- **Offline-first reading.** The app always reads from a local database. If there is no internet it shows what it last downloaded. If there is internet it refreshes.
- **Offline writes are limited on purpose.** While offline the user can create new things (they are queued and sent later). They cannot edit or delete existing things.
- **First launch asks for the server.** The server URL can be anything, so the first screen asks for the URL and an API key, tests the connection, and stores both securely.
- **Looks and feels like the web app.** Same colours, type, spacing, status icons, motion and responsive behaviour, translated to Android.

### Goals
1. Feel as fast and calm as the web UI, on a mid-range phone.
2. Small download (target under 10 MB installed from an AAB, see section 13).
3. Never lose something the user created offline.
4. Never show stale data as if it were fresh; always say when data is old or offline.
5. Be usable one-handed on a phone and well laid out on tablets and foldables.

### Non-goals (version 1)
- Running the aggregator or any source connector on the phone.
- Editing or deleting existing items while offline.
- Push notifications from the server (no push channel exists; see section 12).
- iOS.
- Managing several servers at once.

---

## 2. The offline rules (the contract)

This table is the rule every feature must follow. Tests in section 15 are written against it.

| State | Reading | Creating new | Editing / deleting existing |
|---|---|---|---|
| **Online** (server reachable) | Refresh from server, update local database | Sent immediately | Allowed, sent immediately |
| **Offline** (no network, or server unreachable) | Show the local database; clearly marked as "last updated …" | Allowed. Saved locally with a **Pending** badge and queued | **Not allowed.** Buttons are disabled and explain why |
| **Reconnecting** | Refresh | Queue is sent in order, then data refreshes | Allowed again |

"Existing" means anything the server already has, including things the user created earlier from this phone and that were already sent. Things still **Pending** (created offline, not yet sent) are the one exception, see 7.5.

What counts as **creating** in version 1: new task, new note, new project, new tag. Items created from the share sheet or a shortcut count as new tasks or notes.

What is deliberately online-only even though it looks like "adding": comments on an existing item, links between items, dependencies, attachments, tags added to an existing item. Reason: each of these changes an existing thing, and several have no idempotency protection on the server (section 12), so replaying them could duplicate. **Open decision D1** if you want any of these allowed offline.

---

## 3. Technology choices

Chosen for small size and native feel. Every dependency has to justify its weight.

| Concern | Choice | Why |
|---|---|---|
| Language | Kotlin | Android's first-class language; smallest runtime cost; coroutines for sync |
| UI | Jetpack Compose with **our own theme** (Compose Foundation + a small custom component set) | Material 3 would pull in a look we do not want and extra size. We style components ourselves to match the web |
| Local database | Room (SQLite) | Source of truth for every screen; supports full-text search later |
| Network | Ktor client (OkHttp engine) or Retrofit + kotlinx.serialization | Pick one; both are small. Decide in milestone 0 |
| Background work | WorkManager | Replays the queue and refreshes when the network returns, survives process death |
| Settings and secrets | DataStore for settings; Android Keystore-backed encrypted storage for the API key | Key never stored in clear |
| Images | Coil (only for attachments) | Loaded on demand |
| Dependency injection | Manual constructor injection or Koin | Hilt adds build weight; keep it simple |
| Icons | Our own vector set (the web's status icons and nav icons redrawn) | Do not ship Material Icons Extended (large) |
| Fonts | **Bundled** Inter (400, 500, 600, 700) and JetBrains Mono (400, 500) as app resources | The web loads fonts from Google; the app must work with no internet |
| Min / target SDK | Min 26 (Android 8), target latest stable | Covers essentially all active devices |
| Build | R8 full mode, resource shrinking, AAB with ABI splits, baseline profile | Size and startup |

---

## 4. Architecture

```
UI (Compose screens, our design system)
   ↕ state / events
ViewModels (one per screen; hold UI state, call repositories)
   ↕
Repositories (the only thing screens talk to)
   ├── reads  → Room DAOs (always)
   └── writes → online: API then Room  |  offline: Outbox + Room (pending rows)
Sync engine (pull per screen, reconcile into Room)
Outbox (durable queue of create actions) + OutboxWorker (WorkManager)
Connectivity monitor (network + server reachability → Online / Offline)
API client (typed calls to /api/v1, error mapping)
Secure store (server URL, API key, last-sync timestamps)
```

Rules:
- **Screens never call the network.** They observe Room through repositories. A refresh updates Room, and the screen updates by itself.
- **One direction of truth:** server → Room → UI. A local pending row is the only thing that can exist in Room without the server knowing about it.
- **Single-module app** to start (smaller, faster builds). Split into modules only if build time hurts.

Suggested packages: `ui/` (theme, components, screens), `data/local` (Room), `data/remote` (API), `data/sync`, `data/outbox`, `domain/` (models, rules such as status calculation), `core/` (connectivity, secure store, time).

---

## 5. First launch and sign-in

### 5.1 Connect screen (first launch, and after "Sign out")
- The address field has the cursor on arrival, and Connect sits above the four-step checklist and any error, so they appear below it and the button never moves (plan C7).
Fields:
1. **Server URL** — free text. Examples shown: `https://notes.example.com`, `http://100.64.0.5:8765`.
2. **API key** — password-style field with a show/hide toggle. Placeholder `nmcp_…`.
3. **Connect** button.

Behaviour:
- Normalise the URL: trim spaces, add `https://` if no scheme, remove trailing slashes, remove a trailing `/api` or `/api/v1` if the user pasted it.
- **Test connection**, in order, showing each step with a status icon (same ring / check / diamond icons as the web):
  1. **Server reachable:** `GET /health` → `200 {"status":"ok"}` (no key, not rate limited). This proves only that *a* server answered. [0.3]
  2. **Key accepted and it is NotesMCP:** `GET /api/v1/health` with the key. Success is a 200 whose JSON has `status`, `database`, `sources` and `not_configured`. `401 missing_api_key` / `invalid_api_key` → "That key was not accepted" (a revoked key looks the same as a wrong one). A 200 of another shape, an HTML page or a redirect → "This doesn't look like a NotesMCP server". [0.3, 0.9]
  3. **Who the key is:** `GET /api/v1/agents/whoami`. Today it returns only `{"prefix","display_name","registered"}` [F:agents_whoami_write, P]. With the key-kinds server change it also returns `scope` (`read|write|admin`) and `kind` (`agent|person`) (additive; section 12.4). **Fallback for servers without it:** `GET /api/v1/agents/connected-keys` (allowed for a read key) and pick the entry whose `prefix` equals `whoami.prefix`; it has `scope` and `label` but no `kind` [R#10, F:agents_connected_keys, P].
  4. **Key requirements**, shown as the last step:
     - `kind` must be **`person`** so the phone's changes apply directly, appear as "You", and are not held by agent review rules (decision 12.5). If the server reports `kind: "agent"`, connecting is refused with "This is an agent key. Create a person key in the web app under Settings → Keys." If the server does not report `kind` (older server), the app connects but shows a permanent notice in Settings: "This server treats the app like an AI agent: your changes will wait for review in the Inbox." [R#2]
     - `scope` decides what is offered (section 8.1): `read` = view-only (no creating, no Inbox review); `write` = everything except admin actions; `admin` = everything.
  5. **Time zone:** read `timezone` from `GET /api/v1/nav/counts` (field added by the server-timezone change; absent on older servers, which use UTC). If it differs from the device zone, show the time-zone notice described in 12.5.
- On success: store URL, key, prefix, scope, kind and server time zone; run the first sync (7.2); go to **Today**.
- On failure: show the reason in plain words and keep the fields filled in.

Help text under the key field: "Create a **person** key with **write** access in the NotesMCP web app under Settings → Keys." A **Scan QR code** option is proposed (server change D5, section 12.4).

### 5.2 Network rules for the URL
- **HTTPS** is accepted for any host.
- **Plain HTTP** is accepted only for private addresses: `localhost`, `10.x`, `172.16–31.x`, `192.168.x`, Tailscale `100.64.0.0/10`, and `*.local`. Anything else with `http://` is refused with an explanation, with an advanced "I understand the risk" override stored per server.
- **Self-signed certificates:** not trusted by default. Version 1 shows a clear error. **Open decision D4** (let the user trust one certificate fingerprint).
- Implementation note: Android's cleartext policy is set in the network security config; the app needs `usesCleartextTraffic` enabled and enforces the private-address rule itself in the client.

### 5.3 After sign-in
- The key lives in encrypted storage. The server URL and the identity shown in Settings ("Connected to notes.example.com as key nmcp_ab12…") are not secret.
- **Sign out** clears the key, the queue (after a warning if anything is Pending), and the local database.
- **Change server** is "Sign out" then Connect. The local database is wiped so two servers' data never mix.
- **If the server returns 401 later** (`invalid_api_key`: revoked, expired or rotated; `missing_api_key`: the app sent no key, which is a bug): pause syncing and the queue, keep the local data readable, show a banner "Your key was rejected. Sign in again", and open Connect with the URL pre-filled. Pending creates are kept and sent after the new key is accepted. If the new key has a different prefix, scope and kind are re-read (5.1 steps 3–4).
- Optional (D3): biometric / device-credential lock when the app opens.

### 5.4 Running the server for the phone
Facts from the server code and the probe; the app's own docs and the connect screen's help link should repeat them.

| Situation | What to do | Evidence |
|---|---|---|
| Default listen address | The server listens on **`127.0.0.1:8765`** (`web_host`, `web_port` in `config.py`). A phone on Wi-Fi or Tailscale **cannot reach it** as configured. | `src/notesmcp/config.py`, [R#1] |
| Phone on Wi-Fi / Tailscale | Start with `NOTESMCP_WEB_HOST=0.0.0.0` (or bind the Tailscale address). The server **refuses to bind beyond loopback while no API key exists**; mint one first: `uv run notesmcp --mint-key "Phone" --scope write`. (Choosing the `person` kind when minting comes with the key-kinds change; its exact flag is unconfirmed.) | `security/startup.py check_bind_safety`, `entrypoint.py --mint-key/--scope` |
| Behind a reverse proxy on the same box (for HTTPS) | Set `NOTESMCP_TRUSTED_PROXIES` (or `NOTESMCP_TRUST_PROXY_HEADERS=1`) so the client address comes from `X-Forwarded-For`; otherwise every caller looks like loopback. | [SC §9 C8] |
| USB with `adb reverse tcp:8765 tcp:8765` | Requests arrive from `127.0.0.1` and are **trusted without a key** (actor `local`, full rights) unless `NOTESMCP_REQUIRE_AUTH=1`. The app will look fine while its 401 paths never run. | [R#1, SC §9 C8] |
| Realistic testing (any transport) | Always run the test server with **`NOTESMCP_REQUIRE_AUTH=1`** (keyless loopback → `401 missing_api_key`, verified). `D:\dev\contract-probe\start-test-server.sh <port> --fresh` does this by default and mints write, read, admin, agent and revoked keys. | [R#1, P] |

Plain HTTP is acceptable only on private addresses (5.2); for anything else put the server behind HTTPS.

---

## 6. Connectivity model

Three states, shown in a small status control in the app bar and a banner when not Online:

- **Online:** network available and the last request to the server succeeded.
- **Offline:** no network, airplane mode, or the server could not be reached (timeout, DNS failure, connection refused).
- **Server error:** the server answered with 5xx repeatedly. Treated like Offline for writes, but the banner says the server is having trouble.

How it is decided:
- Android `ConnectivityManager` network callback says whether any validated network exists.
- A network is not enough: the server must answer. After a failure, the monitor marks Offline and retries `GET /health` with backoff (5 s, 15 s, 60 s, then every 5 min while the app is open).
- A successful request of any kind flips back to Online immediately and triggers the queue.
- A `429` is **not** Offline: the server answered. The API client pauses all calls until `Retry-After` has passed (0.5), then continues; the screen keeps its "Updated …" footer. `/health` is exempt from the limit, so reachability checks keep working.

Banner copy:
- Offline: "You're offline. Showing what was saved at 14:32. You can still add new items."
- Offline and server trouble are drawn as a slim one-line status chip (about 28 dp, `StatusChip`, plan B6) above the page, not a full-width bordered block; the "Updated ..." footers stay. A rejected key keeps the full banner because it carries Sign in.
- Server error: "The server isn't responding. Showing saved data."
- Stale-but-online: no banner; the screen shows "Updated just now" or "Updated 3 min ago" in its footer.

---

## 7. Data model and sync

### 7.1 Local database (Room)
Every row also stores `syncedAt` (when it last came from the server). Fields follow the API's own names.

| Table | Key fields (from the API) |
|---|---|
| `items` | `id`, `title`, `body`, `is_task`, `done`, `done_at`, `due_at`, `snoozed_until`, `project_id`, `parent_id`, `archived`, `source`, `created_at`, `updated_at`, `tag_ids`, plus local: `pending` (bool), `localId`, `bodyTruncated`. Full rows come from `find-items` and `items/{id}/view`; task rows (`tasks/view`, `today/view`) have **no** `body`, `parent_id`, `snoozed_until`, `created_at` or `archived`, so they update only the columns they carry [SC §6] |
| `item_tags` | `item_id`, `tag_name`. Names are only available from task rows and `items/{id}/view` (0.7); an item seen only through `find-items` or `search` has `tag_ids` but no names until one of those arrives |
| `item_status` | `item_id`, `status` (open / waiting / overdue / done / placeholder), `days_overdue`, `waiting_on` — from `tasks/view`, `today/view` and `tasks/statuses`. Not from `items/{id}/view.status` or `relationships[*].status`, which report `open` for notes, archived, snoozed and waiting items [R#19g, F:item_view_waiting] |
| `projects` | `id`, `name`, `parent_id`, `archived` from `projects/list`; health, counts, target from `projects/{id}/view` (one call per project, fetched lazily) |
| `account` | `prefix`, `label`, `scope`, `kind` (nullable on older servers), `serverTimezone` (nullable = UTC) |
| `tags` | `name`, `item_count` |
| `dependencies` | `blocker_id`, `blocked_id` (from `graph`) |
| `pins`, `priorities` | `item_id`, `level` (urgent / high / medium / low) |
| `saved_views` | `id`, `name`, `state` (tab, group, order, mine, showDone, q, source) |
| `changes` | the activity feed rows: `id`, `item_id`, `item_title`, `op`, `actor`, `at`, `diff`, `review` |
| `inbox_changes` | unreviewed agent changes with their diff |
| `sources` | `name`, `state` (`ok`, `stale`, `failing`, `not_configured`), `last_sync_age_secs`, `is_remote` (from `nav/counts`) |
| `nav_counts` | inbox, tasks, notes, today |
| `attachments_meta` | id, item id, name, mime, size (files are fetched on demand) |
| `outbox` | queued actions, see 7.5 |
| `sync_state` | per-endpoint `lastSuccessAt`, `lastAttemptAt`, `lastError` |

Search (offline): use a Room FTS table over `title` and `body` of cached items so Search works with no connection (results marked "From saved data"). List downloads are compact, so for most items only the first **280 characters** of the body are cached and searchable offline; a note's full body is cached once it has been opened [0.7]. Server-side features such as "Not synced yet" remote hits need the server and are hidden offline.

### 7.2 What is downloaded, and when
The server has one read endpoint per screen; the app uses them rather than many small calls. **Parameter location matters** (0.6): "query" means URL query string, "body" means a JSON body. Every value is URL-encoded. Full per-screen field mapping: Appendix C.

| Screen / need | Call | Parameters | Notes |
|---|---|---|---|
| Counts, sources, sidebar | `GET /api/v1/nav/counts` | — | tiny; refreshed most often; will carry `timezone` (12.5) |
| Today | `GET /api/v1/today/view` | — | act-now, holding-up chain, rest of week, by project, chart maps, recent, back from snooze, pinned notes. Newer servers cap act-now's overdue rows at the 100 oldest and add `overdue_total` and `overdue_hidden`: the Act now count includes the hidden ones and a "See N more in Tasks" row leads to them (both fields optional; absent means nothing hidden) |
| Tasks | `GET /api/v1/tasks/view` | query `include_done=true|false` | capped at 2000 rows (`truncated: true`); rows carry status, project name, **tag names**, priority. Newer servers add `tab_counts` (`all`, `overdue`, `today`, `waiting`, `nodue`, counted over every row): when the list is cut, the tab counts and the header's open figure come from it and the banner says "the first N of M"; a whole list keeps its own live counts. Without it a cut list shows "N+ open" |
| Status of specific ids | `GET /api/v1/tasks/statuses` | query `ids=a,b,c` (comma list, max 100) | tasks only; notes and unknown ids omitted; 101 ids → `422` |
| Item page | `GET /api/v1/items/{id}/view` | — | item, `tag_names`, `project_name`, relationships, links, last change, priority; body is rendered natively from `item.body` (not `rendered_body`, which is HTML with web links) [R#19b] |
| Item extras | `GET items/{id}/history`, `/comments`, `/attachments`, `/links` | query `limit` (history, comments: 50, max 500) | fetched when the tab opens; comments only for provider items (9.5) |
| Notes list | `GET /api/v1/queries/find-items` | query `is_task=false&compact=true&order_by=updated&order=desc&limit=100`, then `cursor=<next_cursor>` | follow `truncated`/`next_cursor`; keep `order_by`/`order` identical across pages [SC §4]. Newer servers send a 280-character `body` preview in compact rows (the field stays a string; the note page reads the full body from `items/{id}/view`) |
| Archive | `GET /api/v1/queries/find-items` | query `include_archived=true&archived_only=true&compact=true&order_by=updated&order=desc&limit=500`, then `cursor` | an older server ignores `archived_only` and sends every item, so the app still keeps only `archived` rows (up to 20 pages) |
| Project open counts | `GET /api/v1/tasks/by-project` | — | `projects: {id: {open, overdue, waiting, dated, next_due, source}}`, projects without open tasks left out; shown as "N open" on Projects rows. A server without it (`404`) gives the list without counts |
| Projects | `POST /api/v1/projects/list`; `GET /api/v1/projects/{id}/view`; `GET projects/{id}/updates` | body `{"limit":100,"offset":0,"include_archived":false}`; updates query `limit=50` | list has no counts or health; those come from the view (Appendix C) |
| Tags | `POST /api/v1/tags/list` | body `{"offset":0}` (fixed page 200) | names and counts, no ids |
| Map / Tree | `GET /api/v1/graph` | — | `nodes[]` and `blocks: [[blocker, blocked], …]`; archived excluded |
| Upcoming | the cached `tasks/view?include_done=true` rows; for ranges not covered (Tasks truncated) `GET queries/find-items` | query `is_task=true&has_due=true&due_after=<enc>&due_before=<enc>&compact=true&limit=500` | find-items rows have no status: add `tasks/statuses` |
| Inbox | `GET /api/v1/inbox/changes` + Today data + `nav/counts` sources | query `limit=100` (max 500) | `count` is the full total even when the list is cut |
| Activity | `GET /api/v1/activity/feed` | query `limit=50` (max 200), `offset`, `days=30` (1..365) | `truncated` and `next_offset` for paging |
| Agents | `GET agents/connected-keys`, `agents/rules`, `agents/list`; `GET agents/messages` | messages: query **`with_prefix=<peer prefix>`** (required), `limit=50`, `before_message_id` | one messages call per peer; the all-agents thread is admin only [R#15] |
| Sources | `GET /api/v1/sources`, `GET /api/v1/sources/sync-rules` | — | |
| Insights | `POST /api/v1/queries/summarize`; `GET /api/v1/queries/stats` | summarize body `{"group_by":["project","status"]}` (1–2 of `source|project|status|assignee|tag|due_week|created_month|done_week`), optional `source`, `is_task`; stats query `days=14` (1..365), `source` | |
| Search | `POST /api/v1/queries/search` | query `text=<q>&compact=true&limit=50&offset=0`, optional `source`, `remote=auto|off|always` | **no JSON body**; online only; offline falls back to local FTS |
| Palette ("Jump") | `GET /api/v1/palette` | query `q=<text>` | `href` values are web routes; map them (9.16) |
| Saved views, pins, priorities | `GET saved-views`, `GET priorities` (pins are the `pinned` field of every item) | — | |
| Export | `GET /api/v1/export` | — | JSON attachment, streamed to a file from Settings |

**First sync and the rate limit.** The limit is 600 requests per minute per key (0.5). The first sync uses only the list endpoints above, about 12–15 requests: `nav/counts`, `today/view`, `tasks/view?include_done=true`, notes pages of `find-items`, `projects/list`, `tags/list`, `saved-views`, `priorities`, `graph`. It **never fetches items one by one**: item views are fetched only when an item is opened, statuses in batches of 100 ids (`tasks/statuses`), and project views only for project rows on screen. At most 4 requests run at once.

Refresh triggers: app open, pull-to-refresh, returning to the app after 60 s, a timer while a screen is visible (Today and Inbox every 60 s, others every 5 min), and after the queue finishes. That is well under 10 requests a minute. No live connection is held open (the web app also avoids server-sent events).

### 7.3 Reconciling downloads into Room
- Each endpoint's response is treated as authoritative for what it covers. Rows the response contains are inserted or updated; rows that endpoint covers but no longer returns are removed (for example a task that was completed or archived elsewhere). This is done per scope (for example "open tasks"), never globally.
- **Pending rows are never touched by a refresh.** They are only changed by the queue (7.5).
- Whole-set refresh is the version 1 approach because the API has no "changed since" filter. The server caps the Tasks set at 2000. **Server change D2** (an `updated_since` filter or change feed) would make this incremental later.
- A refresh runs in one database transaction so a screen never shows a half-updated set.

### 7.4 Freshness
Every screen footer shows "Updated {ago}" from `sync_state`. Older than 24 h while offline adds a stronger note ("Saved data is from yesterday").

### 7.5 The outbox (creating while offline)
One row per queued action.

| Field | Meaning |
|---|---|
| `id` | local sequence number (defines order) |
| `type` | `create_item`, `create_project`, `create_tag` |
| `payload` | the request body |
| `idempotencyKey` | a UUID generated when the action is queued, sent as `idempotency_key` |
| `state` | `pending` → `sending` → `done` / `needs_attention` |
| `attempts`, `nextAttemptAt`, `lastError` | retry bookkeeping |
| `firstSentAt` | when a request for this action first left the phone (null = never sent) |
| `serverId` | the real id, stored the moment the create succeeds |
| `localRef` | the temporary id used by the screens |
| `followUps` | extra calls that belong to the same create, each with its own done flag (see below) |

**Creating an item** uses `POST /api/v1/items` with body `title`, `body`, `project_id`, `tags` (names), `is_task` and `idempotency_key` (1–200 characters). The server **silently ignores** `due`, `due_at`, `priority` and `parent_id` in this call [0.6, R#19d, P], so each needs its own follow-up after the item exists, and a follow-up is queued **only when the user set that value**:
- **due date** → `PATCH /api/v1/items/{id}` body `{"due": "<ISO date-time with the device offset>"}` [R#7];
- **priority** → `PATCH /api/v1/items/{id}` body `{"priority": "urgent|high|medium|low"}`;
- **parent** (not offered by quick add in v1) → `PATCH /api/v1/items/{id}` body `{"parent_id": …}`.

**Replays are allowed but noisy.** Every write leaves a trace: each due `PATCH` adds a `set_due` history entry and bumps `updated_at`, even with the same value; and a replayed `POST items` with the same key returns the same item (one row, verified) **but logs another `add_item` history entry** [R#19c, P]. While keys are still agent keys (12.4), each of those also adds an Inbox entry [R#2, P]. Priority calls are not logged. So the worker:
1. sends the create; on success stores `serverId` **before** anything else;
2. sends only the follow-ups not yet marked done, marking each as it succeeds;
3. re-sends the create only when no response to it was ever received (lost response); otherwise it never repeats it.

**Idempotency retention.** On the current server a key lives **24 hours** and is global across API keys; a reused key with a different payload silently returns the first item [R#8, P]. Decided server change (12.5): keys kept **30 days** by default (`NOTESMCP_IDEMPOTENCY_TTL_DAYS`), and a reused key with a different payload answers **409**. The app rule, unchanged by the server version: an action that **was sent at least once** (`firstSentAt` set) and is older than the retention window is **never auto-sent again**; it becomes needs-attention ("This may already exist on the server") with **Check** (look it up: `find-items?created_after=<firstSentAt, encoded>&compact=true` and match the title), **Send anyway** and **Discard**. Actions never sent have no key on the server and are safe to send at any age. The app cannot read the server's retention today, so it uses a fixed safe window of **20 hours** (open decision D11).

**Projects and tags.** `POST projects/create` (body `{name, parent_id?}`) is **not idempotent** today: the same body twice made two projects [R#9, P]. The worker always sends `idempotency_key` (ignored by older servers, honoured after feat/idempotency); on a server without the change, before re-sending a project that was already sent once, it calls `projects/list` and treats an exact name match as success. `POST tags/manage` with `{action: "create", name}` is naturally idempotent: a repeat answers `{"changed": false}`, which counts as success [F:tag_create_existing].

**Temporary ids.** A queued item has a local id such as `local:3f2a…`. It appears in lists and on its own item page marked Pending. If a queued task points at a queued project, the payload refers to the project's temporary id, and the worker waits for the project to be created, then swaps in the real id.

**Sending.** FIFO. WorkManager runs the worker when a network is available, with exponential backoff. The worker also runs when the app is opened online. After each success the pending row is replaced by the real item from the response, and the badge disappears.

**Outcomes** (full mapping in Appendix D)
| Server answer | What the app does |
|---|---|
| 200 | mark the step done; after the last step replace the pending row with the server item |
| timeout / no network / 5xx | keep, retry later with backoff; the user sees Pending |
| 401 (`missing_api_key`, `invalid_api_key`) | pause the whole queue, ask the user to sign in again |
| 403 `insufficient_scope` | needs attention: "This key can't create items" (read key; the UI should already have hidden creating, 8.1) |
| 403 `held_by_rule` | needs attention with the server message (only possible while the key is an agent key) |
| 404 `code: not_found` (the project the item pointed at was deleted) | needs attention, offering "Create without project" or Discard |
| 404 with `detail` (no such route) | pause the queue: "The server needs an update" |
| 409 `conflict` on a create (reused idempotency key with a different payload, after feat/idempotency) | needs attention; never retried automatically |
| 422 (`code: validation` with `details.field`/`reason`, or framework `detail[].loc`/`msg`) | needs attention with the field and reason; the user can edit the pending item (allowed, it is still local) or discard it |
| 429 (plain text) | wait `Retry-After` seconds (default 60 if absent), then continue in order |

**Pending items can be edited and deleted by the user**, because they exist only on the phone. This is the one exception to "no edits offline" and it is explicit in the UI.

**Never lost:** the queue is a Room table, so it survives restarts, crashes and reboots. Signing out with Pending items asks for confirmation.

**Queue screen:** Settings → "Waiting to send (3)" lists each pending action with its state, last error, Retry and Discard.

---

## 8. Offline behaviour for every action

When Offline (or Server error), these are **disabled** with a lowered opacity and a snackbar on tap, "You're offline. This needs a connection":

- Edit title or body; checklist ticking in a body.
- Complete, reopen, snooze, unsnooze, archive, restore, delete, duplicate.
- Change due date, project, priority, tags, parent on an existing item.
- Pin and unpin.
- Add or remove dependencies and links; add comments; upload or delete attachments.
- Inbox: accept, revert, accept all.
- Project rename, move, archive; tag merge or delete.
- Agent rules, key management, sources "Sync now", any Settings that change the server.
- Archive: restore and delete for good.
- Saved views: create or delete.

These stay **enabled** offline:
- Everything that only reads, including search over saved data.
- Creating a task, note, project or tag.
- Editing or deleting a **Pending** item.
- Local-only app settings (theme, text size, default screen).

Disabled controls use the same disabled look as the web app and keep their accessibility label plus "unavailable offline".

### 8.1 What the key's scope allows (online too)
Scope is known from 5.1 step 3 and re-read on every app open (cheap: `whoami`, plus `connected-keys` on older servers). The repository refuses an action the scope does not allow; the UI hides admin-only actions and disables write actions with a reason.

| Action | read | write | admin | Evidence |
|---|---|---|---|---|
| Read everything | yes | yes | yes | |
| Create (task, note, project, tag) and all item edits | no — quick add and + are hidden; "View-only key" note in Settings | yes | yes | [0.4] |
| Inbox Accept / Revert / Accept all | no (the server currently allows `accept-all` for a read key; the app must not offer it) | yes, except changes made by this same key | yes | [R#3, P], decision 12.5 |
| Archive: Delete for good, Empty archive | no | **no** — "Open in browser" | yes | [0.4, P] |
| Sources: Sync now, Sync all (also the Jump command `sync-all`) | no | **no** | yes | [0.4, P, F:palette_command] |
| Agents: change Review rules; all-agents message thread | no | **no** | yes | [0.4, P] |

### 8.2 Several items at once
The server's `bulk/*` endpoints are **not used**. They select items by a `query` of find-items filters, have **no id filter**, and drop unknown keys: `bulk/tag` with `{"query":{"ids":["<one id>"]}}` matched and tagged **all 33 items**, and `bulk/apply` with `complete` marked 7 tasks done before failing on a note [R#5, P]. Selection actions in Tasks (complete, snooze, archive, tag, move, priority) are a **loop of single-item calls**, at most 4 in flight, each result shown per row (done, failed with reason). 100 selected items are 100 requests, a sixth of the minute's budget; the loop honours `429` like any other call.

---

## 9. Screens and features

The web app's own structure is kept. On a phone, navigation is the same as the web phone layout (plan D11, decided by the user): a **bottom bar** with Today, Inbox, Tasks, Notes and a **Menu** button, and a floating **+** button for quick add. The bar is fixed; the old "Third tab" setting is gone (its stored preference is removed on first start). Count badges appear only where the number means "needs you" (Today, Inbox, the Menu's Review row, Sources that need attention; Tasks and Notes carry none, as on the web) and are read with their meaning ("4 need action", "1 unread", "3 changes to review"; plan B9). **Search** is an icon in the Today header and in every top-level page header. The **Menu** sheet lists Upcoming and Search, then the web sidebar's **Workspace** (Projects, Tree, Map, Insights, Tags) and **System** (Activity, Agents, Sources, Archive) groups; the list fades at the bottom while more is below, and **Settings** is pinned under it so it never needs scrolling. On larger screens see section 11.

For each screen: what it shows, where the data comes from, offline behaviour, and states (loading skeleton, empty, error).

**Rows on every list** (shared with the web, plan `ui-declutter-plan.md` D1, D2, D7, D9): titles are plain text (`[text](url)` shows `text`, and TalkBack reads the same); the source tag is drawn only when two or more sources are set up; the meta line starts with the due or overdue text, which is never cut (the line may wrap to two), then project, waiting counts, priority and at most two tags plus "+n". A change is told as a sentence ("Due changed to Fri 27 Nov", "Created", "Marked done", "Edited the note"), dated in the server's zone, never as a field name or raw timestamp. After a swipe the toast names the item ("Completed: Call Sam", "Snoozed until Thu 26 Nov: Call Sam"), and a new toast replaces the one before it. A toast sits above the + button when the button is shown (`LocalAddButtonShown`, plan T1), so the button never covers the message or its Undo. Lists leave room under the last row for the + button (`Sizes.fabClearance`). At large font (scale 1.3 and up) a row title may take two lines. The due or overdue text is its own field (`RowContent.due`): normally it leads the meta line, and at large font it gets a line of its own with no limit, so it is never the part that is cut (`LargeFontTest` checks rows and the bottom bar at font scale 2.0). Bottom-bar labels keep one weight and one line (the selected place gets a pill behind its icon), so a label never grows into its neighbour. Review rules on Agents, and Show done / Assigned to me, are whole-row 56 dp switches (`SwitchRow`). A project row has a folder glyph, not the open ring. A remote source's Sync now sits at the end of its own row. The + button is not drawn on the item page, Search, Map, Insights, Sources, Settings, Agents, Activity or Archive, where adding is not the natural action (`Destination.showsAddButton`).

### 9.1 Today
- **Act now:** overdue and due-today tasks, each with status icon, "N days overdue" or due day, project (no tags on Today), Complete and Snooze by swipe (online only).
- **What's holding things up:** the longest waiting chain with the item and what it waits on.
- A **See upcoming** row leads to Upcoming (the old "Rest of this week" list is not drawn; `rest_of_week` stays in the API and the saved data). A group with no rows is not drawn at all; when nothing at all is due Today shows one empty state.
- **Open work by project** (table: open, overdue, waiting, done, progress), **Created vs done** chart (14 days), **This week** numbers, **Recent changes**, **Back from snooze**.
- Capture field at the top: "Call Sam fri #payments" with live highlights (date, tag, priority) that can be tapped to undo (same as the web).
- "Today", overdue and due-today are the **server's** day (`today/view.date`, row `status`, `days_overdue`); the app does not recompute them (decision 12.5). Times are formatted in the device zone.
- Data: `today/view`. Offline: shows saved data; Complete and Snooze disabled; capture creates a queued item.

**Capture sheet** (+ button, share, tile; plan D10): dates are read with the shared grammar (round 4 contract section 4: "fri", "next fri", "this thursday", "dec 4", "4th of december 2027", "in 2 weeks", ISO; a day without a year is the next such day, today included) and an optional time after the date with `!` ("dec 4 !3pm"); Pick a date takes the same phrases with the time as a word ("dec 4 3pm"). Numeric forms like "5/1", "this weekend" and "end of month" stay in the title; the project is one "Project" row showing the chosen path (or No project) that opens the searchable project picker; the field has the cursor and the keyboard as soon as the sheet opens; a recognised date chip shows the day it was read as ("Fri 27 Nov"), not the word typed; offline a line under the field says "You're offline. This will be sent when you're back."; after Add a toast confirms "Added to Inbox", or "Added. Not sent yet" when it was saved offline.

### 9.2 Inbox
- One list that merges four kinds of entries, with filter tabs All / Changes / Sources / Due and a count on each:
  changes awaiting review (who, what happened as a sentence, Keep and Undo). The tab says "Changes", not "Agent changes", because the server cannot yet tell this phone's own writes from an agent's (it needs `actor` data in `inbox/changes`; server follow-up), sources that need attention (needs setup, failing, stale), overdue and due-today items, and items back from snooze.
- The tab-bar badge shows the same total the list shows: `nav/counts.inbox` = unreviewed changes + overdue and due-today tasks + snooze returns today + sources needing attention [SC §6].
- Accept / Revert / Accept all need a write key and are never offered for changes this same key made (8.1). Until the key-kinds change lands, the phone's own creates and edits appear here as agent changes [R#2]; after it, a person key's changes do not enter the review queue.
- Data: `inbox/changes`, `today/view`, `nav/counts`. Offline: read-only.

### 9.3 Tasks
- **Filter text is matched on the server** (`tasks/view?q=`, after the 200 ms pause): it covers every task, not only the rows read so far; the tab counts follow the filter (contract decision) and Load more reads further matches. Offline, the filter narrows the saved rows instead. Search results are not saved.
- Rows show a local assignee as "@Sam" after the project. **Assigned to me** matches what a source marks as mine or a local task assigned to *Your name* (Settings; trimmed, any case), as on the web; with no name and nothing marked mine it is disabled with "Set your name in Settings to filter your own tasks". Selection mode has **Assign** (one name for every selected task, or Unassign).
- **Paging** (servers with `total`/`next_offset`): the list reads the first 2,000 open tasks; a "Load more (N left)" row at the end reads 1,000 more, and later refreshes in the same session keep everything loaded. The header and tabs always show the server's full counts.
- Header with title, "N open · N done".
- Tabs: All open, Overdue, Due today, Waiting, No due date, each with a count; plus **saved views** as extra tabs.
- The tabs sit on one line and scroll sideways (the selected tab is kept in view), so the first row starts in the top third of a phone screen.
- Filter box (title, #tag, project) behind a search icon in the header; it stays open while it holds text.
- A second header icon opens the **Filter and display** sheet: "Show done", "Assigned to me", **Group by** Project / Status / Due / None, **Display** order (default, due date, priority, title) and saved views.
- Rows: status icon, title, due date first, project, priority label, at most two tags plus "+n", source tag only with two or more sources. Selecting rows enables actions on the selection (online only, write key), carried out as one call per item with per-row results (8.2); the server's bulk endpoints are not used.
- Long-pressing a row starts selection: the selection bar (count, Complete, Snooze, Archive, Priority, Cancel on one scrolling line) is drawn over the header, which keeps its space, so the list does not move (plan A11; Today the same).
- **Save as view** stores the current settings (online); saved views are cached for offline.
- Pull to refresh. Tap opens the item.
- Data: `tasks/view`, `saved-views`, `priorities`.

### 9.4 Notes
- **Paging:** the list reads 1,000 notes (pages of 500, total from `with_total`) and ends with "Load more (N left)" (500 more each, kept for the session). The filter matches the notes listed, by title and the 280-character preview.
- List grouped by recency ("Today", "This week", "Earlier"), a filter field, pinned notes on top.
- Tapping a note opens a full-screen reader (the web phone behaviour) with a Back button; **Edit** opens a Markdown editor with the insert toolbar (`[[`, checkbox, `#`, `@`). Editing is online only.
- New note works offline (queued). Wiki links `[[Title]]` resolve against cached notes.
- Markdown rendered natively (headings, lists, task boxes, links, code, pipe tables as a sideways-scrolling grid with a shaded header row, footnotes listed under a rule at the end), not as a WebView, to stay light and match the type scale. Images (`![alt](url)`) are never loaded: they show as a link named by the alt text (or the address), the same decision as the web. `[[Title]]` and `[[Title|text]]` open the saved note of that title (exact case first, then any case); a title not on the phone opens Search for it. Wiki links never become URLs.
- Data: `find-items?is_task=false&compact=true…` (7.2; each item carries `pinned`), full body from `items/{id}/view`. **Gap:** list rows have `tag_ids` but no tag names (0.7), so tags show on a note row only after that note has been opened once (its `tag_names` are then cached). Proposed server fix in 12.4.

### 9.5 Item page
- **Assignee** (tasks): shown as a field ("Nobody" when unset). Local tasks have **Change assignee**: free text up to 100 characters with recent names (`queries/assignees`) and Unassign; synced tasks show their source's assignee read-only. Needs a connection and a write key (the standard message otherwise).
- **Attachments** (DECISIONS 64): tapping a file opens the viewer. Images can be pinched and panned (downsampled to 2,048 px, EXIF-rotated); PDFs show page by page with a "Page N of M" chip, drawn again at the new width after a rotation (the page read is kept); text, code, CSV and JSON show the first 256 KB; markdown renders safely; HTML and SVG are shown as text, never rendered; other files get a card. Every file has Open with and Share. Downloads show progress, failures offer Try again, files over 5 MB are refused with the limit named, and offline only cached copies open. Remove asks first and names the file.
- The **More** sheet (plan C6) has left-aligned rows with icons in three groups: **Edit** (Edit, Add a link, Add a dependency), **Organise** (Move to a project, Add a tag, Pin, Priority) and **Schedule** (Change due date, Plan for today / this evening / tomorrow, Remove the plan, Repeat). The **Due** sheet keeps its presets and adds **Pick a date**: a field that takes the quick-add date words (fri, tomorrow, next week, an ISO date; `PickDate`), shows the day it means ("Due Fri 27 Nov") and says so when it does not understand. Month names ("dec 4") are not understood yet because the shared quick-add parser does not read them.
- Header names what the item is: its project, else "Task" or "Note" (plan A12). "Open project" is drawn as a link. Tags are chips; with a write key each has an x and a tap removes the tag (TalkBack: "Remove tag #x"). History lines are 12 sp in the secondary ink.
- Title with status icon, breadcrumb (project › parents), **key facts** (status, due date, type, priority, project, source), body (rendered Markdown with tickable task boxes online), **Waits on / Holds up** with their statuses, children with progress, links, tabs for **History**, **Comments**, **Attachments**, **Syncs** (for synced sources).
- Action bar: Complete, Snooze, Archive, More (Duplicate, Pin, Move, Priority, Add dependency…). All online only.
- Pending items show a "Waiting to send" banner and can be edited or discarded.
- Data: `items/{id}/view` plus the extras. Synced items from read-only sources are shown with the same "can't edit here" notes as the web.
- Verified details: the **Comments** tab exists only for provider items; for `source: "local"` adding a comment answers `400 read_only` and the list is always empty [R#14, P]. The status shown is derived (`is_task`, `done`, `archived`, `snoozed_until`, plus `item_status`), because the view reports `status: "open"` for notes, archived and snoozed items [R#19g]. In `GET items/{id}`, `blockers` are the items blocking this one and `blocked_by` are the items **this one blocks** (inverse of the name) [R#19a]; the view's `relationships.waits_on` / `holds_up` are unambiguous and are what the app uses.

### 9.6 Upcoming
- Month, Week and Agenda views. Chips show status icon and tint (overdue red, waiting amber). A "Next 14 days" list. Overdue banner at the top. Drag-to-reschedule on the web becomes "Change date" in a date picker (online only).
- Data: the cached `tasks/view?include_done=true` rows (they carry `due_at` and `status`); `GET queries/find-items` with encoded `due_after`/`due_before` plus `tasks/statuses` only for ranges the Tasks set does not cover (7.2). Day columns follow the server's day (12.5).

### 9.7 Projects and Project page
- **Archived** projects are listed in their own section at the end of Projects, each with **Restore** (`projects/unarchive`); the toast names the project ("Restored at the top level" when its parent is archived) and Undo archives it again. Create, rename, new sub-project and move refuse a name an active sibling already has (trimmed, any case, as the server does): checked on the phone first, and a server `409` is shown inside the dialog or picker in the server's words, never only as a toast.
- Projects are a tree: the list indents sub-projects, and a project page shows its breadcrumb ("Payments / Ledger") above the title. **New project** first asks where it goes (Top level or inside a project), then its name; a project page also has **New sub-project** and **Move** (into any project except itself and its own sub-projects, or to the top level). Names are at most 200 characters (the dialog says so and Save is disabled beyond). Archive asks first and names the project. All of these need a connection and a write key (the standard message otherwise). Projects are shown by full path in every picker (capture sheet, Move to a project, item page), with search and recently picked projects first (`ProjectPicker`, `ProjectTree`).
- Projects list: health (on track / at risk / off track from overdue and blocked work), progress bar, open / overdue / waiting counts, next due, Create project (works offline, queued), Rename and Archive (online).
- Project page: status updates timeline, target date, blockers, next due, open tasks, notes, burn-up chart.
- Data: `projects/list`, `projects/{id}/view`, `projects/{id}/updates`. `projects/list` has no counts or health [R#16]: list counts come from `today/view.by_project` (open, overdue, waiting, done, keyed by project **name**); health, progress and next due need `projects/{id}/view`, fetched for rows on screen and cached (Appendix C).

### 9.8 Tags
- Tag list with counts and use bars, a "create tag" field (works offline), merge and delete (online).

### 9.9 Map and Tree
- **Tree, a level at a time** (`GET /tree`): top-level items that have children first (200 per page, "N more"), each opened on demand with its own pages; progress "N of M done" below each item; top-level items without children sit behind **No parent (N)**. Pages are not saved; offline or on a server without `/tree` the saved whole tree from `graph` is shown as before.
- **Map at scale** (servers with map views): Map asks `graph?clusters=1`. Above the server's threshold it lists projects (path, tasks, blocked, overdue; largest blocked first) and opens one project's map (`view=map&project_id=…`, "No project" included) as its own page; below it reads `view=map` (only tasks with a dependency). The Map stays a list (blockers with the tasks waiting on them), not a drawn board. Tree keeps the full `graph`. An older server ignores the parameters and sends the whole graph.
- **Map:** on a phone defaults to the **List** (item, "waits on", blocker), with a note that the graph needs a wider screen, exactly like the web. On tablets the column graph (Can start now / Waiting / Waiting on waiting) with arrows is available. A "Longest wait" banner shows the chain.
- **Tree:** expandable hierarchy with status and progress.
- Data: `graph`.

### 9.10 Insights
- "Created vs done" (here and on Today, one `ActivityChart`, plan B5): a one-line summary ("16 created, 0 done in 14 days"), then all 14 calendar days ending on the latest active day (quiet days drawn as zero, `ChartDays.fill`), created in ink and done in the positive colour, each non-zero bar with its value above it, and every other day labelled with its day of the month.
- Open work table with a "rows" selector (project / assignee / source / tag / due), created-vs-done chart (4 weeks or a quarter), workload by source, who changed things this week, Export CSV (shares the file through Android's share sheet).
- Data: `queries/summarize`, `queries/stats`, `activity/feed`.

### 9.11 Activity
- Feed grouped by day with filters (Everyone / People / Agents, action, kind) and Export CSV. Each row: avatar (YO or AI), "You archived …", the diff in words ("Due date: none → Tue 6 May"), time.
- Data: `activity/feed`. People / Agents come from `is_agent`. Today every API key, including the phone's, is `is_agent: true` [R#2, P]; with a person key (12.5) the phone's own rows become people rows and show as "You". The "kind" filter (task / note) needs `is_task`, which feed rows do not have: it is joined from cached items, and rows whose item is not cached match only "All" (Appendix C).

### 9.12 Agents
- Live agents, changes today and this week, tool set, **Review rules** switches (online only, **admin key only**; read-only for others), keys and sessions, messages between agents.
- Data: `agents/connected-keys`, `agents/rules`, `agents/list`, and `agents/messages?with_prefix=<peer>` once per peer from `agents/list.peers` (without `with_prefix` the server answers 422) [R#15, P].

### 9.13 Sources
- Source table: name, state, last good sync, last attempt, Sync now (online, **admin key only**), Connect or edit. A Sync rules card (read-only). Connecting a source is done in the web app; the app links to it.
- Data: `sources`, `sources/sync-rules`. **Gap:** `sources` has `last_sync_at` but no separate last-attempt time; the app shows last good sync and `error` only (Appendix C).

### 9.14 Archive
- Each row ends in a menu button (plan B2): Restore (the toast says "Restored: <title>" and has Undo) or Delete for good, which asks first. "Empty the archive" asks first and names the count ("All 12 archived items are removed from every device. This cannot be undone."). Deleting for good has no Undo because the server removes the item at once; a delayed delete would be a silent best-effort write.
- Archived items with who archived them and "removed in N days"; Restore (online, write key), Delete for good and Empty archive with a typed confirmation (online, **admin key only**; others get "Open in browser") [0.4].
- Data: there is no archive listing endpoint [R#16]. The app walks `find-items?include_archived=true&compact=true&limit=500` by cursor and keeps rows with `archived: true`. "Who archived" and when come from `activity/feed` events with `op: "archive_item"` (within `days`, max 365); "removed in N days" = `sources/sync-rules.archive_retention_days` minus days since that event. Without a feed event, who is "unknown" and the date falls back to `updated_at` (approximate).

### 9.15 Search
- Opens with the cursor in the box and the keyboard up (plan A5). While empty it lists the last five searches (kept on the phone, newest first; pressing Search or opening a result keeps the text) and a short Jump to list: Upcoming, Projects, Map, Tags, Insights.
- Query box with filters Everything / Tasks / Notes / Not synced, sort (best match, recently edited, due date), a top result card, grouped results with status icons, highlighted matches, plain-text snippets.
- Offline: searches the local database and says so. "Not synced yet" (remote hits) needs the server.
- Data: `POST queries/search?text=…&compact=true&limit=50&offset=…` with **no JSON body** [R#4]. Results have `snippet` with `[term]` marks and no status: statuses come from `tasks/statuses` (100 ids per call). Results have `tag_ids: []` even for tagged items [R#12, P], so result rows show tags only from the local cache. Sorting other than best match is done on the loaded page.

### 9.16 Jump (command palette)
- Opened from the search button. Prefixes `#tag`, `project:x`, `source:x`, `>command`, `@person`. Rows with status icons, source names, a preview panel on wide screens. Offline: searches local data; commands that need the server are disabled.
- Data: `GET palette?q=` → `{kind, label, sub, href, id?, action?}`. `href` values are **web routes** (`/item/<id>`, `/today`, `/search?q=%23backend`) and are mapped to app screens; unknown routes open the browser. Rows have no status: item rows take it from `item_status` or one `tasks/statuses` call. The `sync-all` command (sub "Admin") is shown only to admin keys [F:palette, F:palette_command].

### 9.17 Quick add
- Floating + button opens a bottom sheet: title, optional notes, Task / Note switch, project, "Recognised 3 things" chips for dates, `#tags` and `!priority` that can be undone with a tap. **Works offline** (queued). Opened also by the share sheet and the app shortcut.

### 9.18 Settings
- **Server time zone**: the zone the server's days follow, with how it was chosen (set on the server, the server computer's zone, or UTC as a fallback, from `nav/counts.timezone_source`), read again each time the app starts; a fallback shows a warning to set `NOTESMCP_TIMEZONE`. The phone-zone mismatch notice stays.
- **Your name** (`settings/me`): the name local tasks are assigned to for Assigned to me; saved on the server (shared with the web), read once per session and kept for offline use.
- Choices are left-aligned rows with the current value and a chevron ("Swipe right   Complete  >", "Waiting to send   2  >"), the whole row a 48 dp target (`ValueRow`, plan B3). Sign out is the last thing in the scrolling page, never pinned over it.
- **Account:** server URL, key prefix and label, scope, kind (person / agent / "not reported"), server time zone, connection state, Sign out, Change server. Scope and kind come from 5.1 steps 3–4.
- **Sync:** last sync times, "Waiting to send (N)" queue screen, Refresh now, Clear saved data.
- **Appearance:** theme (System / Light / Dark), text size follows system.
- **Data:** Export (downloads the JSON from `/export` and offers to share it).
- **Notifications:** local reminders for due and overdue items (section 10).
- **Security:** optional app lock, hide content in recents.
- **About:** version, licences, link to documentation.
- Server-side settings (keys, master key, sources, access control) are not recreated in version 1; "Open in browser" links to the web Settings.

### 9.19 Welcome / empty states
- First run after connecting: a short checklist (connect a source, add a task, install the share target), with the same empty-state wording as the web app.

---

## 10. Android-native features

- **Share target:** share text or a link from any app → quick add sheet (Task or Note). Works offline.
- **App shortcuts** (long-press the icon): New task, New note, Today. A `notesmcp://go/<screen>` link (shortcuts, widget) opens a read-only main screen (today, inbox, search, upcoming, tasks, notes, projects, tags, archive, activity, insights, tree, map) and closes any open item first; Settings and Sources cannot be opened by a link.
- **Deep links:** `notesmcp://item/{id}` and `notesmcp://connect?url=…&key=…` (for QR setup).
- **Local reminders:** due and overdue notifications scheduled from the cached data, so they work offline. A daily summary ("3 due today, 1 overdue") at a user-chosen time. Version 1.1 if time is short.
- **Home-screen widget** (Today list): version 2.
- **System integration:** back gesture, edge-to-edge, per-app language, dark theme following the system, text size follows system up to 200%.

---

## 11. Design system parity

The app must look like the web app, not like generic Material. These are the web's actual tokens (`ds.css`).

### 11.1 Colour
| Token | Light | Dark |
|---|---|---|
| background | `#f4f3ef` | `#141311` |
| surface (panels, rows) | `#fbfaf8` | `#1b1a17` |
| sidebar | `#eeede8` | `#181714` |
| selected | `#e1ded6` | `#2a2823` |
| ink (text) | `#16140f` | `#ece8df` |
| ink-2 (secondary) | `#56524a` | `#b8b2a5` |
| ink-3 (tertiary) | `#625e55` | `#a39d90` |
| line | `#dcd9d0` | `#2f2d28` |
| control border | `#8c877e` | `#6d685d` |
| strong line | `#8f8a80` | `#7a7569` |
| signal (overdue, error) | `#a62b22` | `#f26b5d` |
| signal soft | `#f8e3e0` | `#3a2220` |
| wait (waiting, caution) | `#7d540a` | `#d6a447` |
| positive (done, ok) | `#356a40` | `#7fb08a` |
| agent | `#3c5a80` | `#8da8ce` |
| agent background | `#e4eaf3` | `#232b38` |
| text on ink | `#fbfaf8` | `#141311` |

Rules carried over: green means done only; red means "act now" only; state is never colour alone (always icon plus words). No dynamic (wallpaper) colour.

### 11.2 Typography
- **Inter** for all UI text, **JetBrains Mono** only for code, ids and key hints.
- Scale (sp): 12 caption, 13 dense/secondary, 14 body, 16 reading text, 20 section heading, 28 page and note title. **Nothing below 12sp.** Numbers use tabular figures.
- Sentence-case labels, no uppercase transforms, no wide letter spacing, no italics in titles.
- Reading width capped near 68 characters on wide screens.

### 11.3 Shape and spacing
- Corner radius: 6dp controls, 10dp panels and cards; fully round only for avatars and the FAB.
- 4dp grid; screen margins 16dp on phones, 24dp on larger screens; list rows 12dp vertical padding.
- Touch targets at least 48dp (the web uses 44 px on touch screens); icon buttons keep a 48dp hit area around a 20dp icon.
- Borders 1dp in the line colours rather than heavy shadows; one soft shadow for menus and sheets.

### 11.4 Components to build (one library, used everywhere)
Status icon (six shapes: open ring, waiting dot-ring, overdue diamond with mark, done filled check, placeholder dashed ring, note document), source tag (two-letter mono box such as MD, GH, AZ, TD), button (default, primary, quiet), segmented control, tab strip with counts, chip (including undoable recognised-token chips), switch, checkbox, text field, search field, list row, panel, table (compact), progress bar, bar chart, skeleton block, toast/snackbar with Undo, bottom sheet, dialog, menu, avatar (YO / AI), kbd-style key hints (tablet with keyboard), banner (offline, error, info), empty state, pending badge.

### 11.5 Motion
Same durations and curve as the web.

| Token | Value | Used for |
|---|---|---|
| fast | 120 ms | hover/press feedback, colour changes, toggles |
| base | 180 ms | list item appear, tab underline, row expand |
| slow | 240 ms | bottom sheets and drawers |
| hold | 600 ms | the typed-confirmation "hold to confirm" |
| easing | `cubic-bezier(0.2, 0.8, 0.2, 1)` | everything (ease-out) |
| shimmer | 1.4 s loop | loading skeletons |

Rules (from the web's own audit):
- No interaction animation longer than 400 ms. Loops (shimmer, spinners) are the only exception.
- **Frequency decides motion.** Switching bottom tabs, opening Jump, typing, scrolling: no animation. Occasional things (sheets, dialogs, undo toast): short standard motion. Rare things (first-run, empty states): may have a little more.
- Dialogs scale in from 0.96 and fade (160 ms); sheets slide up (240 ms); exits are quicker than entrances.
- Press feedback: a subtle scale to 0.97 and a colour change on buttons and rows.
- New rows fade and rise 8dp (180 ms); completing a task animates the icon to the check and the row fades out of the list (180 ms).
- **Reduced motion:** if the system "remove animations" setting is on, drop movement and scaling but **keep colour and opacity changes** (they are feedback, not decoration).
- Shared-element transition list → item (title and status icon) on phones, kept to 240 ms.

### 11.6 Responsive behaviour
- **Two panes (C8):** when the content area is at least 600 dp (EXPANDED windows, and MEDIUM ones wide enough), Tasks and Notes keep the list on the left and the open item on the right ("Select a task/note" when none); the open row is marked, another item replaces the open one, Back closes it, and a deeper page (the item's project) takes the full width as before. The rail or sidebar is unchanged; the open item survives rotation and folding (it is in the saved back stack). Phones are unchanged.
Uses Android window size classes, mirroring the web's breakpoints (600, 860, 1100 px):

| Window | Layout |
|---|---|
| **Compact** (phones, under 600dp wide) | Bottom bar + Menu, floating +, one pane at a time (Notes list → reader, Tasks list → item), sheets for filters |
| **Medium** (600–839dp: small tablets, unfolded foldables, phone landscape) | Navigation rail on the left, list and detail side by side where it helps |
| **Expanded** (840dp and up) | Persistent sidebar like the web (nav groups Workspace, System, Sources with live status), content area, optional peek panel for the selected task |

A window shorter than 480 dp (a phone in landscape) gets the rail even when it is 840 dp or wider (`WindowSize.of`, plan B8), so the sidebar never eats the little height there is.

Also: edge-to-edge with correct system-bar insets, keyboard (IME) insets so fields stay visible, landscape layouts, foldable posture changes without losing state, text scale up to 200% without clipping, right-to-left layouts, and the same "Map shows a list on narrow screens" behaviour.

### 11.7 Accessibility
- Every icon-only control and every status icon has a content description (the web uses aria labels: "Overdue", "Waiting", "Done", "Open").
- Contrast at least 4.5:1 for text in both themes; state is never colour alone.
- Correct focus and reading order; TalkBack announces pending badges and offline state; live updates use polite announcements.
- External keyboard support on tablets (the web has J/K, C, Ctrl+K, D shortcuts): Ctrl+K for Jump, C for new, arrow keys in lists.

---

## 12. Server contract and what may need to change

The verified contract is section 0; this section says how the app uses it and what the server is changing.

### 12.1 Authentication
- The app sends `Authorization: Bearer nmcp_<prefix>.<secret>` on every `/api/v1` call (`X-NotesMCP-API-Key` is an equivalent alternative) [0.2].
- The phone's key should be a **person** key with **write** scope (5.1 step 4). Admin actions are shown only to admin keys (8.1).
- Over Wi-Fi or Tailscale a key is always required. Over `adb reverse` (loopback) the server trusts keyless calls unless `NOTESMCP_REQUIRE_AUTH=1` (5.4). Missing key → `401 missing_api_key`; wrong, revoked or expired key → `401 invalid_api_key` [F:error_401_missing_key, F:error_401_invalid_key, F:error_401_revoked_key, P].

### 12.2 Errors
Three shapes (0.9). The client maps by `code` first, then by status; a `404` with `detail` means "route missing", a `404` with `code: not_found` means "gone"; `429` is parsed without JSON. The full table, with AppError cases and the user-facing action, is **Appendix D**.

### 12.3 Conventions
- Timestamps: parse as offset date-times; `due_at` / `snoozed_until` keep the sender's offset. The app always **sends** explicit ISO date-times with the device offset (or `Z`), never natural language; `dates/parse` is only a preview (it resolves in UTC today and rejects "next friday") [R#7, F:dates_parse_fail].
- Paging differs per endpoint [SC §4]: `find-items` `limit` 100 / max 500 with `truncated` + opaque `next_cursor` (ignore `next_offset` when using a cursor); `search` 50 / 500 with `next_offset`; `projects/list` body `limit`/`offset` with `total`; `tags/list` fixed pages of 200; `activity/feed` 50 / 200 with `truncated` + `next_offset`; `inbox/changes` 100 / 500, `count` = full total.
- `compact=true` on every list call (0.7).
- Idempotency: see 7.5 (items: verified, 24 h today; projects: not idempotent today; tags: idempotent by name).
- Updating an existing item can send `expected_updated_at`; a stale value answers `409 conflict` ("changed since you read it") [F:error_409_stale_edit]. Unused in version 1 (no offline edits) but available if D1-style offline edits are ever added.

### 12.4 Server changes the app depends on
Status: **in progress** = being built now on the named branch by other agents; **proposed** = suggested, not scheduled; **not needed** = the app works around it. Milestones are in section 16.

| Change | Why the app needs it | Status | Needed by |
|---|---|---|---|
| **Key kinds** `agent` (default) / `person`; person keys apply changes directly, show as "You", are not held by agent rules; `whoami` adds `scope` and `kind` (additive) | Without it the phone's own changes fill the Inbox, show as "AI" and can be held by rules; the connect screen needs scope and kind [R#2, R#10] | in progress (`feat/key-kinds`) | M1 (connect), M3 (creates) |
| **Inbox review guards**: read keys cannot accept or revert (including `accept-all`); a key cannot review its own changes | Today a read key can `accept-all`, and an agent can accept its own changes [R#3, P] | in progress (part of decision 1, `feat/key-kinds`) | M4 (Inbox actions) |
| **Server time zone** `NOTESMCP_TIMEZONE` (IANA, default UTC); day boundaries in that zone; `nav/counts.timezone` | "Today", overdue and week buckets are UTC days today [R#6, P] | in progress (`feat/server-timezone`) | M1 (Today, Tasks) |
| **Idempotency**: keys kept 30 days (`NOTESMCP_IDEMPOTENCY_TTL_DAYS`); `projects/create` accepts `idempotency_key`; reused key + different payload → 409 | 24 h retention and non-idempotent projects can duplicate offline creates [R#8, R#9, P] | in progress (`feat/idempotency`) | M3 (outbox) |
| Advertise the idempotency retention (for example on `nav/counts` or `whoami`) | The app cannot learn the configured TTL; it uses a fixed 20 h window (D11) | proposed | M3 (optional) |
| Tag names on item payloads (`tag_names` in item objects, or ids in `tags/list`); fix `search` / `get-items` returning empty `tag_ids` | Notes, Search and find-items rows cannot show tags [R#12, P] | proposed | M2 (workaround in 9.4 / 9.15 until then) |
| Strict request bodies: reject unknown body fields on `find-items`, `search`, `bulk/*`; refuse an empty bulk query; skip notes in bulk complete | Mistakes fail silently or act on every item [R#4, R#5] | proposed | not needed (app uses query params and single-item loops) |
| Return `400 validation` instead of `500` for an unparseable date in a query | Raw `+` in `due_after` answered 500 [P] | proposed | not needed (app URL-encodes) |
| `archived_only` filter on find-items; counts and health on `projects/list` | Archive and Projects list need extra calls [R#16] | proposed | not needed (workarounds in 9.7, 9.14) |
| `/health` returns `{"status":"ok","service":"notesmcp","api":1}` | Identify the server without a key [R#17] | proposed | not needed (app uses `/api/v1/health` shape) |
| Response schemas in OpenAPI for the dict-returning routes | Generate DTOs instead of hand-writing them [R#18] | proposed | not needed (hand-written DTOs + fixture tests) |
| D2 incremental sync: `updated_since` filter or change feed, explicit deletions | Whole-set refresh is heavier than needed | proposed | after v1 |
| D5 QR connect: Settings → Keys shows `notesmcp://connect?url=…&key=…` as a QR code | Removes typing a long key | proposed | M5 (optional) |
| Push channel (for example Firebase) | "Live" without timers | not needed for v1 | — |

### 12.5 Decisions already made by the product owner
1. **Key kinds.** Keys are `agent` (default) or `person`. The phone's key must be a `person` key so its changes apply directly, show as "You" and are not held by agent rules. `GET /api/v1/agents/whoami` additionally returns `scope` and `kind`. Read keys cannot accept or revert Inbox changes, and an agent cannot review its own changes. (Server change in progress, `feat/key-kinds`.)
2. **Time zone.** The server gets `NOTESMCP_TIMEZONE` (IANA name, default UTC; the owner will use `Asia/Kolkata`); `nav/counts` exposes `timezone`. The app shows "today", overdue and due-today from the **server's** day boundaries, using the server-provided views (`today/view`, `tasks/view`, row `status`, `days_overdue`) instead of recomputing; it formats times in the **device** zone; when the device zone differs from the server zone it shows a notice ("Your phone is on GMT+1; your server counts days in Asia/Kolkata") on Today and in Settings. A server without the field is treated as UTC. (Server change in progress, `feat/server-timezone`; the field's exact format beyond "IANA name" is unconfirmed until it lands.)
3. **Idempotency.** Keys are kept 30 days (configurable via `NOTESMCP_IDEMPOTENCY_TTL_DAYS`); project creation gains an optional `idempotency_key`; a repeated key with a different payload returns 409. The app still treats creates that were sent and are older than the retention as needs-attention rather than auto-sending them (7.5). (Server change in progress, `feat/idempotency`.)

---

## 13. Non-functional targets

These are targets to be measured, not results.

| Area | Target |
|---|---|
| Install size | Under 10 MB from the app bundle on a typical device (fonts and our own icons included, no heavy libraries) |
| Cold start to first screen of saved data | Under 1 s on a mid-range phone (baseline profile) |
| Scrolling | 60 fps on lists of 2000 tasks (paged queries, stable keys, no work in composition) |
| Memory | Never load all item bodies at once; bodies are fetched on open, lists use compact previews |
| Battery | No always-on connection; background work only through WorkManager with network constraints; periodic refresh at most every 30 min when allowed |
| Data use | Per-screen read endpoints; images and attachments on demand only; honour "data saver" |
| Offline | Every screen renders from Room with the network off |
| Privacy | No analytics or third-party SDKs; no network calls except to the user's server |

Security:
- API key in Keystore-backed encrypted storage; never logged; never in backups (`allowBackup=false`, no cloud backup of the database).
- Local database relies on Android file-based encryption. Optional SQLCipher is **D6** (adds roughly 3 MB).
- Optional screenshot and recents protection; optional app lock.
- Sign out wipes the key, database, queue and cached files.

---

## 14. Navigation map

```
Connect (first run)
└─ Main
   ├─ Today ──────── Item
   ├─ Inbox ──────── Item
   ├─ Tasks ──────── Item, Filter & display sheet, Quick add
   ├─ Notes ──────── Reader → Editor (online), New note
   ├─ Map ────────── List / Graph → Item
   └─ Menu
      ├─ Upcoming, Projects → Project, Tree, Insights, Tags
      ├─ Activity, Agents, Sources, Archive
      ├─ Search, Jump
      └─ Settings → Account, Sync (queue), Appearance, Data, Notifications, Security, About
Global: floating + (Quick add), offline banner, share target, shortcuts
```

---

## 15. Testing

Every rule has a positive and a negative test.

- **Unit:** URL normalisation and the HTTP/private-address rule; status calculation; the Markdown and snippet cleaners; the outbox state machine; temporary-id remapping; reconciliation (kept, updated, removed, pending untouched).
- **Database:** Room migrations, FTS queries, transactions during refresh.
- **Mapper tests from fixtures:** every hand-written DTO is parsed from the captured responses in `D:\dev\contract-probe\fixtures\` (copied into the app's test resources), including the error fixtures and the `error_429.json` wrapper (status, headers, plain-text body).
- **Contract tests against a real server:** start the repository's own server with a temporary database and **`NOTESMCP_REQUIRE_AUTH=1`** (`start-test-server.sh <port> --fresh` does both and mints write, read, admin, agent and revoked keys), then run the client against it: every endpoint in section 7.2 with its query/body placement, the idempotent create (same key twice → one item), scope gating (read key 403 on create; write key 403 on each admin action in 8.1), and the 401/403/404/409/422/429 mapping of Appendix D.
- **Offline rule tests** (with a fake connectivity layer):
  - Offline: create works and shows Pending; edit, complete, delete are disabled and do nothing.
  - Reconnect: the queue sends in order; no duplicates when the response was lost (retry with the same key); needs-attention cases surface; 401 pauses the queue.
  - A pending item can be edited and discarded; an existing item cannot.
  - Sign out with pending items asks first.
- **UI tests:** Compose tests for each screen in loading, empty, error, offline and pending states; screenshot tests in light and dark at compact, medium and expanded widths, compared with the web's boards.
- **Motion tests:** durations at or under the budget; with "remove animations" on, movement is gone and colour changes remain.
- **Accessibility:** TalkBack labels present; contrast checks for both themes; touch targets at least 48dp; text scale 200%.
- **Manual device matrix:** a small phone, a large phone, a tablet, a foldable, Android 8 and the latest version.

---

## 16. Milestones

| # | Milestone | Done when |
|---|---|---|
| 0 | **Foundations** | Project, theme tokens, bundled fonts, icon set, component library, connect-screen shell; API client hand-written with DTOs tested against the fixtures (0.8); contract test harness running against the repo's server with `NOTESMCP_REQUIRE_AUTH=1` |
| 1 | **Connect and read** | First-run connect and test (scope and kind, with the connected-keys fallback; time-zone notice); secure storage; Room; sync of nav counts, Today and Tasks; Today and Tasks screens with skeletons, empty and error states; connectivity monitor, offline banner, 429 pause. Needs key kinds and server time zone (12.4) for the full behaviour; works with fallbacks without them |
| 2 | **Read everything** | Item, Notes (reader), Inbox, Activity, Upcoming, Projects, Tags, Map, Tree, Insights, Agents, Sources, Archive, Search and Jump (online plus local fallback); responsive layouts at three widths |
| 3 | **Create and queue** | Quick add (with recognised dates, tags, priority), new note, new project, new tag; outbox with per-step follow-ups, stored server ids, retention window, temporary ids, replay worker, needs-attention flow, queue screen; share target and shortcuts. Needs the idempotency change (12.4) for projects; uses the name lookup without it |
| 4 | **Online editing** | All online-only actions (complete, snooze, edit, archive, move, priority, pin, comments on provider items, links, selection actions as single-item loops), with the disabled-offline behaviour from section 8 and the scope rules from 8.1 |
| 5 | **Polish and release** | Motion pass against the web, reduced motion, accessibility pass, local reminders, app lock option, size and startup budgets met, store listing or sideload build |

---

## 17. Open decisions

Settled since draft 1 (no longer open): the key's scope and kind come from `whoami` (decision 12.5 #1, server change in progress, with the connected-keys fallback); the time-zone rule (12.5 #2); idempotency retention and project idempotency (12.5 #3); OpenAPI exists but DTOs are hand-written (0.8); bulk actions are single-item loops (8.2).

- **D1** Should any "changes an existing thing" action be allowed offline (for example adding a comment)? Recommendation: no for version 1. *Unchanged.* (Comments are also impossible on local items, 9.5.)
- **D2** Add an incremental sync endpoint on the server? Recommendation: yes, after version 1 ships. *Now listed as proposed server work (12.4); still the owner's call.*
- **D3** Biometric app lock: include in version 1? Recommendation: optional setting. *Unchanged.*
- **D4** Support self-signed certificates by trusting one fingerprint? Recommendation: version 1.1. *Unchanged.*
- **D5** QR-code connect (server change)? Recommendation: yes, small and removes the worst typing. *Now listed as proposed server work (12.4); still the owner's call.*
- **D6** Encrypt the local database with SQLCipher? Recommendation: off by default; Android's own encryption is enough for most users. *Unchanged.*
- **D7** Distribution: sideloaded APK only, or Play Store? Affects signing, listing and the privacy declaration. *Unchanged.*
- **D8** App name, package name and icon. *Unchanged.*
- **D9** Is tablet layout a priority for version 1, or phone first with tablet in milestone 5? *Unchanged.*
- **D10** Local reminders in version 1 or 1.1? *Unchanged.*
- **D11** *New.* How does the app learn the server's idempotency retention? Recommendation: the server advertises it (12.4, proposed); until then the app uses a fixed 20 h window, which is safe on every server but sends more items to needs-attention than a 30-day server requires.
- **D12** *New.* On a server that does not report `kind`, should Connect allow the key (with the permanent "treated as an agent" notice, 5.1) or refuse it? Recommendation: allow with the notice, since the server change is in progress.
- **D13** *New.* Notes and Search rows cannot show tag names until the proposed server change (12.4). Accept the workaround (tags appear after a note is opened), or make that server change a milestone 2 requirement?

---

## 18. Out of scope for version 1

Provider connectors on the phone, editing or deleting existing items offline, several servers at once, push notifications from the server, iOS, a home-screen widget, attachments upload while offline, voice input, and managing keys, the master key or access control from the app.

---

## Appendix A — Endpoint matrix

All under `/api/v1` except `GET /health` (public). "q:" = query parameters, "b:" = JSON body. Scope = minimum key scope (read unless stated). Shapes: [SC §6] and Appendix C.

**Reads**

| Call | Parameters |
|---|---|
| `GET /health` (no key) · `GET health` · `GET agents/whoami` · `GET nav/counts` · `GET today/view` · `GET graph` · `GET saved-views` · `GET priorities` · `GET sources` · `GET sources/sync-rules` · `GET agents/connected-keys` · `GET agents/rules` · `GET agents/list` · `GET export` | — |
| `GET tasks/view` | q: `include_done` |
| `GET tasks/statuses` | q: `ids` (comma list, ≤100) |
| `GET items/{id}/view` · `GET items/{id}` · `GET items/{id}/relationships` · `GET items/{id}/attachments` · `GET attachments/{id}/file` | — |
| `GET items/{id}/history` · `GET items/{id}/comments` | q: `limit` |
| `GET items/{id}/links` | q: `offset_outgoing`, `offset_incoming` |
| `GET queries/find-items` (POST accepted, still query-only) | q: `limit`, `offset`, `cursor`, `order_by` (`created|due|title|updated`), `order`, `compact`, `project_id`, `tag_ids` (repeatable), `is_task`, `done`, `due_before`, `due_after`, `has_due`, `include_snoozed`, `include_archived`, `ready_only`, `source`, `no_project`, `assigned_to_me`, `updated_before`, `created_after`, `done_after` |
| `POST queries/get-items` | b: `ids` (≤100), `compact` (returns `tag_ids: []`) |
| `POST queries/search` | q: `text` (required), `limit`, `offset`, `compact`, `source`, `remote` |
| `POST queries/summarize` | b: `group_by` (1–2 dimensions), `source`, `is_task` |
| `GET queries/stats` | q: `days`, `source` |
| `POST projects/list` | b: `limit`, `offset`, `include_archived` |
| `GET projects/{id}` · `GET projects/{id}/view` | — |
| `GET projects/{id}/updates` | q: `limit` |
| `POST tags/list` | b: `offset` |
| `GET palette` | q: `q` |
| `GET dates/parse` | q: `text` |
| `GET inbox/changes` | q: `limit` |
| `GET activity/feed` | q: `limit`, `offset`, `days` |
| `GET agents/messages` | q: `with_prefix` (required), `limit`, `before_message_id` |

**Creates** (allowed offline, queued; scope write): `POST items` b: `title`, `body`, `project_id`, `tags`, `is_task`, `idempotency_key` · `POST projects/manage` b: `action: create`, `name`, `parent_id`, `idempotency_key` · `POST tags/manage` b: `action: create`, `name`. Follow-ups: `PATCH items/{id}` b: `due` / `parent_id` / `priority`.

**Writes** (online only; scope write unless marked): `POST items/{id}/done` b: `force` · `undone` · `snooze` b: `until` · `unsnooze` · `archive` · `restore` · `duplicate` b: `title_suffix`; `PATCH items/{id}` b: `pinned, priority, plan, plan_evening, repeat, title, body, is_task, due, project_id, parent_id, add_tags, remove_tags, clear_due, clear_project, expected_updated_at`; `PATCH items/{id}/body` b: `body, expected_updated_at`; `POST items/{id}/body/task` b: `line, checked`; `POST items/{id}/comments` b: `body` (provider items only); `POST links`, `links/remove` b: `from_item_id, to_item_id, link_type`; `POST dependencies/add`, `remove` b: `blocker_id, blocked_id`; `POST items/{id}/attachments` b: `file_name, content_base64` (≤5 MiB); `DELETE attachments/{id}`; `POST inbox/changes/{id}/accept`, `revert`, `accept-all`; `POST projects/rename` b: `project_id, name` · `move` b: `project_id, parent_id` · `archive` b: `project_id`; `POST projects/{id}/updates` b: `body, health`; `POST projects/{id}/target` b: `target`; `POST tags/add`, `remove` b: `item_id, tags`; `POST tags/manage` b: `action, name, new_name`; `POST saved-views` b: `name, state`; `DELETE saved-views/{id}`.

**Admin only:** `POST archive/delete` b: `ids` (≤500) · `POST archive/empty` b: `confirm: "EMPTY ARCHIVE"` · `POST agents/rules` b: `rule, enabled` · `POST sources/sync` b: `source?` (all sources when omitted), `wait?`; answers `{results: {name: {outcome, error}}}` · `GET agents/thread`.

**Not used by the app:** `POST bulk/snooze`, `bulk/archive`, `bulk/tag`, `bulk/apply` (query-based, no id filter, 8.2).

## Appendix B — Mapping to the web app's boards

The web phone boards to match are Inbox (20), Map (21), Note (22), Item (23), Tasks (24) and Today (25); the desktop boards cover Today, Insights, Project, Map, Tags, Tree, Projects, Agents, Activity, Sources, Item, Archive, Notes, Connect a source, Settings, Attachment viewer, Welcome, Search, Upcoming, Command palette and quick add, Tasks and Inbox, plus Sidebar, States, Foundations and Components (28–31). Android screens must be reviewed against the matching board at compact, medium and expanded widths, in both themes, before each milestone closes.

## Appendix C — Screen-to-endpoint data matrix

Cross-checked against the fixtures named in the right-hand column. "Row" = task row (`tasks/view`, `today/view`, `projects/{id}/view`); "Item" = item object (`find-items`, `items/{id}/view.item`). **Gap** marks a field the screen needs that no endpoint returns, with the workaround.

| # | Screen | Calls (parameters) | Fields the screen needs → where they come from | Fixtures |
|---|---|---|---|---|
| 0 | Connect (5.1) | `GET /health`; `GET health`; `GET agents/whoami`; fallback `GET agents/connected-keys`; `GET nav/counts` | reachable → `/health` 200; key valid and NotesMCP → `health` keys `status, database, sources, not_configured`; prefix → `whoami.prefix`; scope, kind → `whoami.scope/kind` (after feat/key-kinds) or `connected-keys.keys[prefix].scope` (no kind); server zone → `nav/counts.timezone` (after feat/server-timezone; absent = UTC) | health_root, health_api, agents_whoami_write, agents_connected_keys |
| 1 | Today (9.1) | `GET today/view`; capture → Creates (Appendix A) | date → `date`; act-now rows → `act_now[]` (`id, title, status, days_overdue, due_at, project, source, tags, priority`); holding-up chain → `holding_up[] {id,title,done}`, root first; rest of week → `rest_of_week[]`; by-project table → `by_project[] {project, open, overdue, waiting, done}` (`open` includes overdue and waiting; progress = done / (open + done)); chart → `created_per_day`, `done_per_day` (sparse date maps: fill missing days with 0); this week → `week {done, done_last_week, overdue, open}`; recent → `recent[] {kind, item_id, title, at}`; back from snooze → `back_from_snooze[] {id,title,source}`; pinned notes → `pinned_notes[]`. **Gap:** holding-up entries have no status → `item_status` cache or one `tasks/statuses` call. **Unconfirmed:** how many days the chart maps cover (the fixture has one day) | today_view |
| 2 | Inbox (9.2) | `GET inbox/changes?limit=100`; Today data; `GET nav/counts` | agent changes → `changes[] {id, item_id, item_title, source, op, actor, at, diff}`; diff in words → each `diff` field → `[old, new]`, creation `{"__created__": [null, title]}`; total → `count`; due entries → `today/view.act_now`; snooze returns → `today/view.back_from_snooze`; source problems → `nav/counts.sources[]` with `state` ≠ `ok`; badge → `nav/counts.inbox`. Accept / Revert visibility → account scope (8.1). **Gap:** "made by this key" → rows carry the actor **label**, not the prefix; compare with the key's label (**unconfirmed** that labels are unique); the server guard (12.4) is the real protection | inbox_changes, today_view, nav_counts |
| 3 | Tasks (9.3) | `GET tasks/view?include_done=false|true`; `GET saved-views` | rows → `tasks[]` (`status, title, tags, priority, due_at, source, project, assigned_to_me, waiting_on, holds_up`); header "N open" → `counts.all`, "N done" → `done_total`; tabs → `counts.all / overdue / due_today / waiting / no_due` (`counts.open` counts only status `open`); capped → `truncated`; server clock → `now`; saved views → `views[] {id, name, state}` | tasks_view, tasks_view_include_done, saved_views |
| 4 | Notes (9.4) | `GET queries/find-items?is_task=false&compact=true&order_by=updated&order=desc&limit=100` (then `&cursor=…`) | title, preview, updated → Item `title, body (≤280), body_truncated, updated_at`; project → `project_id` through cached `projects/list`; pinned → `pinned` on each item; full body → `items/{id}/view.item.body`. **Gap:** tag names (only `tag_ids`) → shown after the note is opened (`tag_names`); server fix proposed (12.4, D13) | find_items_notes_compact, item_view_note |
| 5 | Item (9.5) | `GET items/{id}/view`; tabs: `GET items/{id}/history?limit=50`, `/comments?limit=50` (provider items), `/attachments`, `/links`; files `GET attachments/{id}/file` | title, body, due, type, source, done → `item`; project → `project_name`; tags → `tag_names`; priority → `priority`; breadcrumb → `relationships.ancestors[] {id, title, …}`; waits on / holds up / children and progress → `relationships.waits_on, holds_up, children, progress_done/total`; links → `links.outgoing/incoming`; last change → `last_changed {actor, op, at}`; attachments → `attachments[] {file_name, mime_type, size_bytes, inline, url}` (`url` is server-relative); history → `changes[] {op, actor, at}`; pinned → `item.pinned`. **Gaps:** status of the item and of related items (`status` and `relationships[*].status` say `open` for waiting, notes, archived, snoozed) → `item_status` / `tasks/statuses`; "Syncs" tab → only `external_url`, `external_id`, `meta`, `remote_attachments` exist; what the web's Syncs tab shows beyond them is **unconfirmed** | item_view_*, item_history, item_links, item_attachments_png, item_comments_local_empty |
| 6 | Upcoming (9.6) | cached `tasks/view?include_done=true`; beyond it `GET queries/find-items?is_task=true&has_due=true&due_after=<enc>&due_before=<enc>&compact=true&limit=500` + `GET tasks/statuses?ids=…` | chips → row `title, status, due_at`; overdue banner → rows with `status: overdue`; next 14 days → rows by `due_at`. find-items rows have no status → `tasks/statuses` | tasks_view_include_done, find_items_upcoming_week, tasks_statuses |
| 7 | Projects and Project (9.7) | `POST projects/list` body `{"limit":100,"offset":0}`; `GET today/view`; per visible row `GET projects/{id}/view`; `GET projects/{id}/updates?limit=50` | name, parent, archived → `projects[]`; open / overdue / waiting / done → `today/view.by_project` (keyed by **name**; duplicate names are possible [R#9]); health, progress, next due, target → `projects/{id}/view` `health, counts {done,total,overdue,waiting}, next_due[], target_at, days_to_target`; page: `updates[]`, `burnup[] {at, scope, done}`, `blocking[]`, `tasks[]`, `notes[]`. **Gap:** list health needs one view call per project → fetched for visible rows only | projects_list, project_view, project_updates, today_view |
| 8 | Tags (9.8) | `POST tags/list` body `{"offset":0}` | name, count, use bar → `tags[] {name, item_count}` (counts include archived items); paging → `truncated, next_offset` | tags_list |
| 9 | Map and Tree (9.9) | `GET graph`; `GET today/view` | nodes → `nodes[] {id, title, status, due_at, days_overdue, source, parent_id, waiting_on, is_task, project_id}`; arrows → `blocks [[blocker, blocked]]`; longest wait → `today/view.holding_up`; tree progress → computed from `parent_id` and `status` (archived items are not in the graph) | graph, today_view |
| 10 | Insights (9.10) | `POST queries/summarize` body `{"group_by":["<rows>","status"]}`; `GET queries/stats?days=28` (or 90); `GET activity/feed?days=7&limit=200` | open-work table → `rows[] {group, count, open, done, overdue, waiting}` (groups are names, `"No project"` bucket); created vs done → `stats.created_per_day / done_per_day`; workload by source → `stats.by_source {total, open_all, open_tasks, done}`; who changed things → feed `actor`, `is_agent`. Note: `stats.by_project` is keyed by project **id** in the fixture (the contract text says name) | queries_summarize, queries_stats, activity_feed |
| 11 | Activity (9.11) | `GET activity/feed?limit=50&offset=…&days=30` | rows → `events[] {id, item_id, item_title, source, op, actor, at, is_agent, diff, review, refused, needed, revertable}`; paging → `truncated`, `next_offset`. **Gap:** task / note "kind" filter → `is_task` is not in events; joined from cached items, else "All" only | activity_feed |
| 12 | Agents (9.12) | `GET agents/connected-keys`; `GET agents/rules`; `GET agents/list`; per peer `GET agents/messages?with_prefix=<prefix>&limit=50` | keys and changes → `keys[] {label, prefix, scope, last_used_at, expires_at, changes_today, changes_week, last_change}`, `pending_review`, `changes_week`; tool set → `toolset`; rules → `rules[] {rule, label, enabled}`; agents → `agents[] {prefix, display_name, registered_at, last_seen_at}` (the "live" threshold is **unconfirmed**: copy the web's rule once checked); messages → `messages[] {id, from_prefix, to_prefix, body, created_at, acked_at}`, `next_cursor` | agents_connected_keys, agents_rules, agents_list, agents_messages |
| 13 | Sources (9.13) | `GET sources`; `GET sources/sync-rules` | name, state, last good sync → `sources[] {name, identity, is_remote, state (ok/stale/failing/not_configured), last_sync_at, last_sync_age_secs, error, items_total}`; rules card → `interval_secs, background_sync, archive_retention_days`. **Gap:** "last attempt" is not returned → show last good sync and `error` | sources, sources_sync_rules |
| 14 | Archive (9.14) | `GET queries/find-items?include_archived=true&compact=true&limit=500` (then `&cursor=…`); `GET activity/feed?days=365&limit=200`; `GET sources/sync-rules` | archived items → Items with `archived: true` (filtered client-side); who and when → feed events `op: "archive_item"`; "removed in N days" → `archive_retention_days` minus days since archive. **Gap:** no archive timestamp on items → feed event, else `updated_at` (approximate) | find_items_archived, activity_feed, sources_sync_rules |
| 15 | Search (9.15) | `POST queries/search?text=…&compact=true&limit=50&offset=0` (no body); `GET tasks/statuses?ids=…` | rows → `items[]` Item plus `snippet` (`[term]` marks); not synced → `remote_hits[]` (shape **unconfirmed**: empty in fixtures); sources searched → `searched_sources[]`; spelling → `did_you_mean`; status → `tasks/statuses`. **Gap:** tags (`tag_ids: []`) → local cache only | search, search_no_hits, tasks_statuses |
| 16 | Jump (9.16) | `GET palette?q=…`; `GET tasks/statuses?ids=…` | rows → `items[] {kind, label, sub, href, id, action}`; navigation → map `href` web routes to app routes; status → `item_status` / `tasks/statuses` | palette, palette_tag, palette_command, palette_empty_q |
| 17 | Quick add (9.17) | `POST items`; follow-ups `PATCH items/{id}` body `{"due":…}` then `{"priority":…}`; optional `GET dates/parse?text=` | project picker → cached `projects/list`; tag suggestions → cached `tags/list`; date preview → `dates/parse {ok, date, iso, days_from_today}` or `{ok: false, reason}` (always 200; UTC day today); result → Item | item_create, item_patch_due, item_priority, dates_parse_ok, dates_parse_fail |
| 18 | Settings (9.18) | `GET agents/whoami` (+ fallback `connected-keys`); `GET nav/counts`; `GET export` | account → `prefix`, `label` (connected-keys), `scope`, `kind`; server zone → `nav/counts.timezone`; export → `{exported_at, items[], projects[], tags[{id,name}], dependencies, pinned, priorities}` saved as a file | agents_whoami_write, agents_connected_keys, export |
| 19 | Welcome (9.19) | `GET nav/counts`; `GET sources` | "connect a source" done → any `sources[]` with `is_remote` and not `not_configured`; "add a task" done → `nav/counts.tasks > 0` | nav_counts, sources |

## Appendix D — Error handling table

The client maps in this order: no response → transport errors; then `code` (shape A); then status with `detail` (shape B); then status alone. Shapes: 0.9 and [SC §3]. These AppError cases replace the shorter list of draft 1.

| Observed | Shape / fixture | AppError | What the user sees / what the app does |
|---|---|---|---|
| no network, DNS failure, connection refused, timeout | — | `Offline` / `ServerUnreachable` | offline banner (6); writes disabled; queue waits |
| 5xx (including the `500` for an unparseable query date) | `{"detail":"Internal Server Error"}` [P] | `Server(status)` | "The server is having trouble"; reads keep saved data; queue retries with backoff. A 500 in a contract test is treated as a client bug until proven otherwise |
| 401 `missing_api_key` | gate shape, F:error_401_missing_key | `Unauthorized(Missing)` | should not happen (the app always sends the key): logged once, then handled like the next row |
| 401 `invalid_api_key` (wrong, revoked or expired) | gate shape, F:error_401_invalid_key, error_401_revoked_key | `Unauthorized(Invalid)` | pause sync and queue; banner "Your key was rejected. Sign in again"; Connect with the URL filled (5.3) |
| 403 `insufficient_scope` | A, `details {needed, actual}`, F:error_403_scope, error_403_scope_admin_needed | `Forbidden(needed, actual)` | "This key can't do that (needs admin access)"; refresh the stored scope; hide or disable the action (8.1); queued creates → needs attention |
| 403 `held_by_rule` | A, `details {rule}`, F:error_403_held_by_rule | `HeldByRule(rule, message)` | show the server message ("held by your rule: …"); not retried. Expected to stop for person keys (12.5) |
| 403 `csrf_blocked` | gate shape, F:error_403_csrf_blocked | `Server(403)` (bug) | cannot happen for a Bearer client over the network [SC §9 C8]; logged as a client bug |
| 400 `read_only` | A, `details {source, item_id}`, F:error_400_read_only_comment | `ReadOnlyItem` | "This item can't be changed from here"; the UI should not have offered it (comments on local items, 9.5) |
| 400 `{"detail":"Invalid JSON body"}` | B, F:error_400_invalid_json | `Server(400)` (bug) | generic failure message; logged as a client bug |
| 404 `not_found` | A, F:error_404_item, error_404_project, error_404_change, error_404_saved_view | `NotFound` | "This no longer exists"; remove the row from Room; a queued create pointing at a deleted project → needs attention (7.5) |
| 404 `{"detail":"Not Found"}` | B, F:error_404_unknown_route | `RouteMissing` | "The server needs an update for this feature"; the feature stays disabled until the next connect |
| 409 `conflict` | A, F:error_409_stale_edit, error_409_saved_view_name, error_409_conflict_already_reviewed | `Conflict(message)` | stale edit → reload the item, "Changed elsewhere; your edit was not saved"; duplicate saved-view name → field error; already reviewed → refresh the Inbox silently; reused idempotency key with another payload (after feat/idempotency) → needs attention |
| 409 `blocked_by_dependencies` | A, `details {blocker_ids}`, F:error_409_blocked_by_dependencies | `Blocked(blockerIds)` | "Waiting on N items" with links; offer "Complete anyway" (`done` with `force: true`) |
| 409 `cycle_detected` | A, F:error_409_cycle | `Cycle` | "That would make the items wait on each other" |
| 422 `validation` | A, `details {field, reason}`, F:error_422_validation, _due, _priority, _note_done, _bad_cursor, _statuses_too_many, _tag_blank, _snooze_unparseable, _attachment_too_large, _bad_order_by, _summarize_group_by | `Validation(field, reason)` | shown next to the field; `bad_cursor` → restart paging from the first page; `note_done` → hide Complete on notes |
| 422 framework | B, `detail[] {loc, msg, type}`, F:error_422_framework_missing_field, _wrong_type, _missing_query, error_422_path_param_type | `Validation(last element of loc, msg)` | same display; a missing **query** parameter is a client bug (wrong parameter location, 0.6) |
| 413 | B plus `limit`, F:error_413_body_too_large | `TooLarge(limit)` | "Too large to send (limit 8 MB)"; attachments are checked against 5 MiB before sending |
| 429 | plain text, `Retry-After`, F:error_429 | `RateLimited(retryAfter)` | no message for background work; pause the client for `Retry-After` seconds, then continue; a user action waiting on it shows "Busy, trying again in N s" |
| 303 / 307 | `Location` header [SC §1, §3C] | `Server(status)` (bug) | redirects are not followed; a 303 to `/settings/login` means the app called a session-only route |

---

## Changelog

### Draft 2 (2026-11-14)
Each revision and the evidence for it. Paths are relative to `D:\dev\contract-probe\`; line numbers are those of the files on 2026-11-14. [P] = re-probed on the test server (port 18892).

| Revision | Section | Evidence |
|---|---|---|
| Added "Verified server facts" | 0 | `server-contract.md` §1–5, §9 (l.15–215, 491–562); fixtures cited inline; [P] |
| Connect: `/health` is generic; key and identity checked with `/api/v1/health`; scope and kind from `whoami` (key kinds) with the `connected-keys` fallback; person-key requirement; time-zone step | 5.1 | `RISKS.md` #10 (l.90–96), #17 (l.140–145), #2 (l.19–29); `server-contract.md` C1–C2 (l.493–503); fixtures `health_root`, `health_api`, `agents_whoami_*`, `agents_connected_keys`; [P] whoami has no scope, connected-keys readable with a read key; owner decisions 1–2 |
| 401 codes named; revoked = invalid | 5.3, 12.1, D | `server-contract.md` §2 (l.74–86), C7 (l.530–532); fixtures `error_401_*`; [P] |
| New "Running the server for the phone" | 5.4 | `RISKS.md` #1 (l.6–17); `server-contract.md` C8 (l.534–552); repo `src/notesmcp/config.py` (`web_host = "127.0.0.1"`, `web_port = 8765`), `security/startup.py` (`check_bind_safety`), `entrypoint.py` (`--mint-key`, `--scope`); [P] keyless loopback → 401 with `REQUIRE_AUTH=1` |
| 429 is not offline; `/health` exempt | 6 | `server-contract.md` §5 (l.198–215); fixture `error_429`; [P] 600 accepted, then 429 `text/plain` with `retry-after`; another key unaffected; `/health` 200 |
| Room: which endpoint fills which column; tag names only from rows and the item view; statuses not from the item view | 7.1 | `server-contract.md` §1 (l.41–46), task row (l.232–241); `RISKS.md` #12 (l.104–111), #19g (l.167–168); fixtures `item_view_waiting` vs `tasks_view` |
| Offline search covers only the first 280 characters of unopened bodies | 7.1 | `server-contract.md` §4 (l.192–196) |
| find-items and search use **query** parameters, with exact names; parameter table | 7.2, A, C | `RISKS.md` #4 (l.38–44); `server-contract.md` §1 (l.18–25), §4 (l.163–196), §6; fixture `openapi` (`in: query`); [P] JSON body ignored (32 items, 26 tasks); search with a body → 422 `loc ["query","text"]` |
| URL-encode query values; raw `+` → 500 | 0.6, 12.4, D | `RISKS.md` #7 (l.65–71); `server-contract.md` §4 (l.189–190); [P] 500 (the contract recorded "0 items") |
| First sync never fetches items one by one; request budget | 7.2 | `server-contract.md` §5 (l.212–215), C9 (l.554–557); [P] |
| Agents messages need `with_prefix` | 7.2, 9.12 | `RISKS.md` #15 (l.128–130); [P] 422 without it |
| Create ignores due / priority / parent; follow-ups only when set; replays allowed but noisy; store `serverId`, resend only unfinished follow-ups | 7.5 | `RISKS.md` #19c–d (l.158–162); `server-contract.md` §1 (l.24), C5 (l.515–521); [P] fields ignored; two PATCHes → two `set_due`; replayed create → same id, one row, **two `add_item` history and Inbox entries** |
| Idempotency: 24 h, global, silent mismatch today; decided 30 days + 409; sent-and-old creates → needs attention; 20 h app window | 7.5, 12.5, D11 | `RISKS.md` #8 (l.73–80); `server-contract.md` C3 (l.505–509); [P] same key with another payload, and from another key → first item; owner decision 3 |
| Projects not idempotent; tags idempotent by name | 7.5 | `RISKS.md` #9 (l.82–88); fixtures `project_create`, `tag_create`, `tag_create_existing`; [P] two projects |
| Outcomes table: 403 scope vs rule, 404 gone vs route missing, 409, two 422 shapes, plain-text 429 | 7.5, D | `RISKS.md` #13 (l.113–121); `server-contract.md` §3 (l.106–161); error fixtures |
| Scope gating: admin-only archive delete / empty, sync, agent rules, agents thread; accept-all never offered to read keys | 8.1, 9.2, 9.12–9.14, 9.16 | `RISKS.md` #11 (l.98–102), #3 (l.31–36); `server-contract.md` §2 (l.96–102); [P] write key → 403 `needed: admin` on all six; read key `accept-all` → 200; app key accepted its own change |
| Validation runs before the scope check | 0.4 | [P] write key `{}` to `archive/empty` → 422 |
| Selection actions are single-item loops; bulk endpoints not used | 8.2, 9.3, A | `RISKS.md` #5 (l.46–53); fixture `bulk_tag`; [P] `bulk/tag` with `{"query":{"ids":[…]}}` matched all 33 items |
| Today and Upcoming use the server's day; time-zone notice | 9.1, 9.6, 12.5 | `RISKS.md` #6 (l.55–63); `server-contract.md` §1 (l.33–36); [P] `today/view.date` `2026-11-13` at 00:25 IST; owner decision 2 |
| Inbox badge composition; own changes appear as agent changes until key kinds | 9.2 | `server-contract.md` §6 (l.261–262); `RISKS.md` #2; [P] app-key `set_due` listed in `inbox/changes` |
| Notes rows lack tag names | 9.4, C, D13 | `RISKS.md` #12; fixture `find_items_notes_compact` |
| Comments only for provider items; derived status; `blockers` / `blocked_by` trap; native Markdown from `item.body` | 9.5 | `RISKS.md` #14 (l.123–126), #19a–b, #19g; fixture `error_400_read_only_comment`; [P] 400 `read_only` |
| Projects list counts from `today/view.by_project`, health from the view | 9.7, C | `RISKS.md` #16 (l.132–138); fixtures `projects_list`, `project_view`, `today_view` |
| Activity: `is_agent` true for the app key today; kind filter needs a join | 9.11, C | `RISKS.md` #2; fixture `activity_feed`; [P] app-key events `is_agent: true` |
| Archive listing via find-items and the feed; retention from sync-rules | 9.14, C | `RISKS.md` #16; fixtures `find_items_archived`, `sources_sync_rules` |
| Search: query parameters, no tags, statuses via `tasks/statuses` | 9.15, C | `RISKS.md` #4, #12; fixture `search`; [P] `tag_ids: []` for items that find-items shows tagged |
| Palette `href` values are web routes; `sync-all` is admin | 9.16 | fixtures `palette`, `palette_command` |
| Section 12 rewritten: auth, error mapping, paging, server-change table, owner decisions | 12 | `RISKS.md` #1–#19; owner decisions 1–3 (brief of 2026-11-14) |
| OpenAPI exists at `/openapi.json`; main read models untyped; DTOs hand-written from fixtures | 0.8, 12.4, 15, 16 | `RISKS.md` #18 (l.147–151); `server-contract.md` §1 (l.52–57), C4 (l.511–513); [P] `/openapi.json` 200 without a key |
| Contract tests with `NOTESMCP_REQUIRE_AUTH=1`; mapper tests from fixtures | 15 | `RISKS.md` #1, #18 |
| Milestones 0, 1, 3, 4 updated; every "To verify" replaced | 16 | all of the above |
| Open decisions annotated; D11–D13 added | 17 | `RISKS.md` #8, #2, #12 |
| Appendix A rewritten with parameter location and scope | A | `server-contract.md` §2, §4, §6; fixture `openapi` |
| Appendix C (screen-to-endpoint matrix) and Appendix D (error table) added | C, D | the fixtures named in each row |
| `android-dev-rules.md` §5: AppError list aligned with Appendix D | rules §5 | fixtures `error_403_held_by_rule`, `error_404_unknown_route`, `error_409_*`, `error_413_body_too_large` |
