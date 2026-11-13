# NotesMCP server contract, as observed (for the Android app)

Observed on 2026-11-13/14 by calling a seeded test server with curl. Server: repo
`NotesMCP` at commit `ab8c0e6` (branch `docs/android-app-spec`), `veloceframework 0.22.0`,
`uv run notesmcp --web` equivalent, `NOTESMCP_SOURCES=local`, `NOTESMCP_REQUIRE_AUTH=1`.
Every shape below was seen on the wire; the matching file in `fixtures/` is the full captured
response (keys scrubbed to `<API_KEY>` etc.). Where the spec (`claudedocs/android-app-spec.md`)
disagrees, it is called out with **Spec mismatch** and listed in `RISKS.md`.

Contents: 1 Conventions · 2 Authentication · 3 Errors · 4 Pagination and compact · 5 Rate limits ·
6 Endpoints (Appendix A, in order) · 7 Enums · 8 Fixture index.

---

## 1. Conventions

- Base path `/api/v1`. JSON in and out. Successful creates return **200**, never 201.
- **Body vs query.** A route reads a JSON body only for parameters it declares as body fields.
  Plain parameters are **query-string parameters even on POST**. Unknown body fields are
  **silently ignored** (no 422). Concretely:
  - `POST /queries/find-items` and `POST /queries/search` take **query parameters only**; a JSON
    body is ignored (find-items then returns the unfiltered default page; search returns 422
    `text` missing). Use `GET /queries/find-items?...` (what the web app does).
  - `POST /items` ignores `due`, `due_at`, `priority`, `parent_id`.
  - `POST /projects/create` ignores `idempotency_key`.
- **Timestamps.** `created_at`, `updated_at`, `done_at`, change `at`, attachment `created_at`
  are ISO 8601 UTC with microseconds: `"2026-11-13T18:23:37.456926+00:00"`.
  `due_at` and `snoozed_until` are stored **with whatever offset the client sent**:
  `"due_at": "2026-11-07T17:00:00+05:30"` (sent with +05:30) vs `"2026-11-20T09:00:00+00:00"`
  (sent as `Z`). Date-only input `"2026-11-20"` is stored as `"2026-11-20T00:00:00+00:00"`.
  Natural language (`"tomorrow 9am"`) is resolved **in UTC** (`2026-11-14T09:00:00+00:00`).
  Parse every timestamp as an offset date-time; do not assume `Z`/`+00:00`.
- **"Today" is the UTC day.** `today/view.date`, `nav/counts.today`, task `status` (`overdue`),
  `days_overdue`, `tasks/view.counts.due_today`, week buckets and "back from snooze" all use
  `datetime.now(UTC)` and UTC midnight, not `NOTESMCP_DISPLAY_TIMEZONE`. Observed: at
  00:08 local time (UTC+05:30) on 14 Nov, `today_view.date` was `"2026-11-13"`.
- **Status rule** (`services/_shared.py`): `done` if done; else `overdue` if `due_at < UTC midnight
  today` (date granularity: a task due today at 17:00 is still `open` at 23:54); else `waiting`
  if it has open blockers; else `open`. `placeholder` for provider placeholders. `days_overdue`
  is also filled for done items (e.g. `"status":"done","days_overdue":1`); ignore it when done.
- **Tags.** Item payloads carry `tag_ids` (ULIDs), never names. Names come only from
  `tasks/view` / `today/view` rows (`tags: ["backend"]`), `items/{id}` and `items/{id}/view`
  (`tag_names`), and `export` (`tags: [{id,name}]`). `tags/list` returns `{name,item_count}`
  without ids. Tag names are normalised: `"Mixed Case Tag"` -> `"mixed-case-tag"`.
  `queries/search` and `queries/get-items` return **`tag_ids: []` even for tagged items**
  (find-items and `items/{id}` return them correctly).
- **Ids** are 26-char Crockford ULIDs (`01M7B2D7FGZD6YR7H1PBWKYCMW`). Change-log ids are integers.
- Trailing slash: `/api/v1/nav/counts/` -> `307` to the slash-less URL.
- Gzip: responses over 1 KiB are gzip-encoded when `Accept-Encoding: gzip` is sent.
- Every response except gate rejections (401) carries `x-request-id`; most carry
  `x-ratelimit-limit/remaining/reset`.
- OpenAPI 3.1 document: `GET /openapi.json` (no key needed, even with `REQUIRE_AUTH=1`),
  Swagger UI `/docs`, ReDoc `/redoc` (both load assets from cdnjs). `info.version` is `"0.1.0"`
  (the package version). 169 paths, 131 under `/api/v1`. Request parameters are accurate
  (find-items params are `in: query`); routes returning `dict` have **no response schema**
  (`"200": {"description": "Successful Response"}`), e.g. `today/view`, `tasks/view`,
  `items/{id}/view`, `nav/counts`. Saved as `fixtures/openapi.json`.

## 2. Authentication

Accepted headers (verified):

| Header | Result |
|---|---|
| `Authorization: Bearer nmcp_<prefix>.<secret>` | 200 |
| `authorization: bearer <token>` (lower case), extra spaces, trailing spaces | 200 |
| `Authorization: <token>` (no scheme) | 200 |
| `X-NotesMCP-API-Key: <token>` | 200 (equivalent) |
| `X-NotesMCP-API-Key: Bearer <token>` | 200 |
| `Authorization: Token <token>` / HTTP Basic | 401 `invalid_api_key` |
| bad `Authorization` + good `X-NotesMCP-API-Key` | 401 (`Authorization` wins if non-empty) |
| empty `Authorization:` + good `X-NotesMCP-API-Key` | 200 |

Gate responses (no `x-request-id`, no `WWW-Authenticate`):

```json
// 401, no key                         fixtures/error_401_missing_key.json
{"code": "missing_api_key", "message": "Provide Authorization: Bearer nmcp_<prefix>.<secret> or X-NotesMCP-API-Key header."}
// 401, wrong key, garbage, revoked key  fixtures/error_401_invalid_key.json, error_401_revoked_key.json
{"code": "invalid_api_key", "message": "Token is invalid or revoked."}
// 401, server has no keys at all and the caller is not loopback (from code; not reachable on the seeded server)
{"code": "no_api_keys", "message": "No API keys minted. Visit /settings/security/api-keys ..."}
```

Revoked and invalid are indistinguishable (same code, same message, same status, both headers).
Note these gate bodies have **no `details` key**, unlike domain errors.

Scopes `read < write < admin`. Scope failures are **403**:

```json
// fixtures/error_403_scope.json   (read key, POST /items)
{"code": "insufficient_scope", "message": "this key has scope 'read' but the operation needs 'write'",
 "details": {"needed": "write", "actual": "read"}}
```

Observed scope per Appendix A write (write key unless stated):

| Needs | Endpoints |
|---|---|
| write (403 for read key, verified) | `POST items`, `items/{id}/done`, `PATCH items/{id}`, `items/{id}/priority`, `items/{id}/pin`, `projects/create`, `tags/create`, `saved-views`, `inbox/changes/{id}/accept`, `inbox/changes/{id}/revert`, `DELETE attachments/{id}` |
| **admin** (403 for write key, verified) | `POST agents/rules`, `POST archive/delete`, `POST archive/empty`, `POST sources/sync-all/wait`, `POST sources/sync-source`, `GET agents/thread` |
| **nothing** (read key succeeds) | `POST inbox/changes/accept-all` — read key got `200 {"accepted": 7}` (server bug, RISKS #3) |

Loopback, `adb reverse` and forcing the key: see answer C8 below and RISKS #1.

## 3. Errors

Three different shapes exist. The client must accept all three.

**A. Domain errors** (`web/errors.py`): `{"code", "message", "details"}`, `details` always an
object (possibly `{}`).

| Status | `code` | `details` | Example fixture |
|---|---|---|---|
| 400 | `read_only` | `{source, item_id}` | `POST items/{id}/comments` on a local item |
| 400 | `not_aggregator` | `{}` | (not reachable: server always runs the aggregator) |
| 403 | `insufficient_scope` | `{needed, actual}` | `error_403_scope.json`, `error_403_scope_admin_needed.json` |
| 403 | `held_by_rule` | `{rule}` | `error_403_held_by_rule.json` (agent rule "hold deletes" on, app key archives) |
| 404 | `not_found` | `{}` | `error_404_item.json`, `error_404_project.json`, `error_404_change.json` |
| 404 | `unknown_source` | `{}` | |
| 409 | `conflict` | `{}` | `error_409_stale_edit.json`, `error_409_saved_view_name.json`, `error_409_conflict_already_reviewed.json` |
| 409 | `blocked_by_dependencies` | `{blocker_ids: [...]}` | `error_409_blocked_by_dependencies.json` |
| 409 | `cycle_detected` | `{}` | `error_409_cycle.json` |
| 422 | `validation` | `{field, reason}` | `error_422_validation.json` (`{"field":"title","reason":"must not be empty"}`) |

```json
// fixtures/error_422_due.json
{"code": "validation", "message": "due: unrecognized date: 'blah blah'",
 "details": {"field": "due", "reason": "unrecognized date: 'blah blah'"}}
// fixtures/error_409_blocked_by_dependencies.json
{"code": "blocked_by_dependencies", "message": "blocked by 1 unresolved dependencies",
 "details": {"blocker_ids": ["01M7B38D0G7Z6EAHS3M6A3EJR8"]}}
```

**B. Framework (Veloce) errors**: `{"detail": ..., "status_code": n}`, no `code`.

```json
// 422 missing body field          fixtures/error_422_framework_missing_field.json
{"detail": [{"loc": ["body", "name"], "msg": "Missing required parameter: name", "type": "value_error.missing"}], "status_code": 422}
// 422 wrong type                   fixtures/error_422_framework_wrong_type.json  (is_task: "maybe"; note "yes" is coerced to true)
{"detail": [{"loc": ["body", "is_task"], "msg": "Invalid value for is_task: expected bool", "type": "type_error"}], "status_code": 422}
// 422 missing query param          fixtures/error_422_framework_missing_query.json (search with text in the body)
{"detail": [{"loc": ["query", "text"], "msg": "field required", "type": "missing"}], "status_code": 422}
// 400 malformed JSON               fixtures/error_400_invalid_json.json
{"detail": "Invalid JSON body", "status_code": 400}
// 404 unknown route                fixtures/error_404_unknown_route.json
{"detail": "Not Found", "status_code": 404}
// 413 body > 8 MiB                 fixtures/error_413_body_too_large.json
{"detail": "Request body exceeds MAX_CONTENT_LENGTH", "status_code": 413, "limit": 8388608}
```

Useful: a 404 with `detail` means "this server does not have that route" (older server), a 404
with `code: not_found` means "that thing is gone".

**C. Non-JSON**: rate limiting returns **`429 text/plain` body `Too Many Requests`** with
`Retry-After` (seconds) — see section 5. `/api/v1/settings/*` without a browser session returns
`303` to `/settings/login?...` (HTML); an HTTP client that follows redirects gets an HTML 200.

Other limits observed: request body hard cap 8 MiB (413 above); attachment decoded size
5 MiB (`422 validation`, `content_base64: file is larger than 5 MiB`); an item body of 7 MiB was
accepted and is returned in full by non-compact reads.

## 4. Pagination and `compact`

| Endpoint | Params | Default / max | Next page |
|---|---|---|---|
| `GET queries/find-items` | `limit`, `offset`, `cursor` (query) | 100 / 500 (larger clipped; `0` or negative -> 1) | `has_more`, `next_cursor`; `next_offset` also set |
| `POST queries/search` | `limit`, `offset` (query) | 50 / 500 | `truncated`, `next_offset` (no cursor, no total) |
| `POST projects/list` | `limit`, `offset` (body) | 100 / 500 | `truncated`, `total`, `next_offset` |
| `POST tags/list` | `offset` (body) | fixed page 200 | `truncated`, `total`, `next_offset` |
| `GET items/{id}/links` | `offset_outgoing`, `offset_incoming` | page 500 | `truncated{}`, `totals{}`, `next_offsets` |
| `GET activity/feed` | `limit`, `offset`, `days` (query) | 50 / 200; days 30, clamped 1..365 | `has_more` |
| `GET inbox/changes` | `limit` | 100 / 500 | none (`count` is the full total) |
| `GET items/{id}/history`, `/comments` | `limit` | 50 / 500 | none |
| `GET agents/messages` | `with_prefix` (required), `limit`, `before_message_id` | 50 | `next_cursor` |
| `GET tasks/view` | `include_done` | cap 2000 rows | `truncated: true` when capped |
| `POST queries/get-items` | `ids` (body) | max 100 | n/a (`total` = found count) |
| `GET tasks/statuses` | `ids` (comma list) | max 100 | n/a |

find-items cursor walk (limit 10, 32 items): pages of 10/10/10/2, `has_more` true/true/true/false,
`next_cursor` an opaque base64 string, then `null`. With a cursor, `next_offset` is still `10` on
every page (meaningless; ignore it). Bad cursor -> `422 validation {"field":"cursor","reason":"not a valid cursor"}`.
`order_by` in `created|due|title|updated` (default `updated`), `order` `asc|desc` (default `desc`);
keep both identical across cursor pages.

find-items filters (all query): `project_id`, `tag_ids` (repeatable), `is_task`, `done`,
`due_before`, `due_after`, `include_snoozed` (default false), `include_archived` (default false),
`ready_only`, `source`, `no_project`, `assigned_to_me`, `updated_before`, `created_after`,
`done_after`, `has_due`. Date params must be URL-encoded: `due_after=2026-11-14T00:00:00+05:30`
with a raw `+` silently returns **0 items, no error**; `%2B05:30` or `Z` works.

`compact=true` (find-items, get-items, search): bodies longer than **280 characters** are cut to
280 and `body_truncated: true`; shorter bodies are unchanged with `body_truncated: false`
(`fixtures/find_items_notes_compact.json`: "Meeting notes 12 Nov" `[true, 280]`). Without
`compact`, full bodies are returned (up to the 8 MiB body cap). `tasks/view`, `today/view`
rows have no body at all.

## 5. Rate limits

- Default: **600 requests per 60 s sliding window**, bucketed **per API key prefix** (other keys
  unaffected: while one key got 429s another got 200). Requests without a verified key are
  bucketed by client address.
- Headers on every limited route: `x-ratelimit-limit: 600`, `x-ratelimit-remaining`,
  `x-ratelimit-reset` (seconds). On 429 also `retry-after`. Body `text/plain` `Too Many Requests`.
- Reached in a burst of 800 parallel requests: 270-480 x 200 then 429s
  (`fixtures/error_429.json` wraps the captured status/headers/body).
- Exempt: `/health`, `/healthz`, `/readyz`, `/metrics`, `/api/v1/events` (SSE).
- Tighter per-route overrides relevant to a client: `sources/sync-all` 10/min (fixed window);
  `sources/{github,todoist,azure,notion,blob}/sync` 30/min; `agents/send` 120/min;
  `agents/register` 20/min; `agents/recv`, `agents/drain` 300/min; `/settings/login` token
  bucket 10/min burst 5 (non-loopback only); `/settings/security/api-keys` 10/min.
- A polling app (nav/counts + today + inbox every 60 s, others every 5 min) uses well under
  10 requests/min. The risk is a first sync that calls `items/{id}/view` per row: 600 items in a
  minute exhausts the budget; use `tasks/view`, `queries/get-items` (100 ids) and
  `tasks/statuses` (100 ids) instead.

## 6. Endpoints (Appendix A order)

Shapes are abbreviated with `…`; see the fixture for the full response. "Item" means the item
object:

```json
{"id": "01M7B2D7FGZD6YR7H1PBWKYCMW", "title": "Reconcile failed refunds from last sprint",
 "body": "Seeded task t01.", "is_task": true, "done": false, "done_at": null,
 "due_at": "2026-11-07T17:00:00+05:30", "snoozed_until": null,
 "project_id": "01M7B2D7DQSXWJ2KNSTQV713CG", "tag_ids": ["01M7B2D7EFHJZGEW8AWXXNTFV4"],
 "created_at": "2026-11-13T18:23:37.456926+00:00", "updated_at": "2026-11-13T18:23:37.479148+00:00",
 "archived": false, "source": "local", "parent_id": null, "body_truncated": false}
```
Nullable: `done_at`, `due_at`, `snoozed_until`, `project_id`, `parent_id`. `body` is `""` when empty.

"Task row" (used by `tasks/view`, `today/view`, `projects/{id}/view`):

```json
{"id": "…", "title": "…", "status": "overdue", "days_overdue": 6, "due_at": "2026-11-07T17:00:00+05:30",
 "done": false, "assigned_to_me": false, "project_id": "…", "project": "Payments revamp",
 "source": "local", "ref": "…", "waiting_on": 0, "holds_up": 0, "tags": ["backend"],
 "priority": "urgent", "updated_at": "…"}
```
Nullable: `due_at`, `project_id`, `project`, `priority`. No `body`, `parent_id`, `snoozed_until`,
`created_at`, `archived` (spec 7.1 `items` fields must come from find-items / item view).

### Reads

**`GET /health`** (outside `/api`, no key, not rate-limited) -> `200 {"status":"ok"}`. Same for
`/healthz`. `GET /readyz` -> `{"status":"ready","database":"ok","sources":{"ok":0,"stale":0,"failing":0,"not_configured":0}}`
(503 `{"status":"unavailable",…}` if the DB is down; `"degraded"` when a source is stale/failing).

**`GET /api/v1/health`** (key required) -> `fixtures/health_api.json`
```json
{"status": "ready", "database": "ok", "sources": {}, "not_configured": []}
```
`sources` is keyed by remote source name (local is not listed).

**`GET nav/counts`** -> `fixtures/nav_counts.json`
```json
{"inbox": 10, "tasks": 23, "notes": 6, "today": 4,
 "sources": [{"name": "local", "state": "ok", "age_secs": null, "remote": false}],
 "sources_attention": 0}
```
`inbox` = unreviewed changes (6) + overdue/due-today tasks (4) + snooze returns today + sources
needing attention. `state` in `ok|stale|failing|not_configured`.

**`GET today/view`** -> `fixtures/today_view.json`. Keys: `date` (UTC date string),
`act_now[]` (task rows: overdue + due today), `holding_up[]` (`{id,title,done}` — the longest
waiting chain, ordered root first), `rest_of_week[]` (task rows), `week`
(`{done, done_last_week, overdue, open}`), `by_project[]` (`{project, open, overdue, waiting, done}`,
`"No project"` bucket), `created_per_day` / `done_per_day` (`{"2026-11-13": 33}` sparse maps),
`recent[]` (`{kind: created|edited|completed|archived…, item_id, title, at}`),
`back_from_snooze[]` (`{id,title,source}`), `pinned_notes[]` (`{id,title,updated_at}`).

**`GET tasks/view?include_done=false`** -> `fixtures/tasks_view.json`
```json
{"tasks": [ <task row>, … ], "counts": {"all": 23, "open": 14, "no_due": 4, "overdue": 3, "due_today": 1, "waiting": 6},
 "done_total": 4, "truncated": false, "now": "2026-11-13T18:38:30.1+00:00"}
```
`include_done=true` adds done rows and `counts.done`. Snoozed tasks are included (status
`open`); archived are not. `open` counts only status `open` (not waiting/overdue).

**`GET tasks/statuses?ids=a,b,c`** -> `fixtures/tasks_statuses.json`
```json
{"01M7B38CR2SH15KW7PQAS8DZZC": {"status": "overdue", "days_overdue": 6, "waiting_on": 0},
 "…": {"status": "done", "days_overdue": 1, "waiting_on": 0}}
```
Max 100 ids (101 -> `422 validation {"field":"ids","reason":"at most 100 ids per request"}`).
Notes, archived-unknown and unknown ids are omitted; duplicates collapse; no `ids` -> `{}`.

**`GET items/{id}/view`** -> `fixtures/item_view_*.json`. Keys: `item` (Item), `project_name`
(nullable), `tag_names[]`, `external_url` (`""` for local), `external_id`, `source`, `meta` (`{}`),
`last_changed` (`{actor, op, at}`, nullable), `links` (`{outgoing[], incoming[]}`),
`relationships` (see below), `days_overdue`, `placeholder`, `remote_attachments[]`,
`priority` (nullable), `rendered_body` (server-rendered **HTML**; wiki links become
`<a class="wikilink" href="/item/<id>">`, task boxes `<input data-task-line="10" …>`, code is
Pygments HTML), `status`. Notes, archived and snoozed items all report `status: "open"` here.

**`GET items/{id}`** -> `fixtures/item_get.json`: `{item, project_name, tag_names, blockers[],
blocked_by[], relationships, last_changed}`. Naming trap: `blockers` = items that block this one;
`blocked_by` = items **this one blocks** (t06: `blockers:[t05]`, `blocked_by:[t13]`).

**`GET items/{id}/relationships`** -> `fixtures/item_relationships.json`
```json
{"item_id": "…", "ancestors": [], "children": [{"id","title","done","source","is_placeholder","external_url","status","descendants_done","descendants_total"}],
 "progress_done": 0, "progress_total": 2, "progress_overdue": 0,
 "waits_on": [{"id","title","done","source","is_placeholder","external_url","status"}],
 "holds_up": […], "root_blockers": […], "is_blocked": true}
```

**`GET items/{id}/history?limit=`** -> `{"item_id", "changes": [{"op": "set_due", "actor": "Claude agent (test)", "at": "…", "request_id": "…"}]}`
(newest first; one PATCH can log several ops with one `request_id`; priority and pin changes are not logged).

**`GET items/{id}/comments`** -> `{"item_id", "source": "local", "comments": []}` for local items
(`{author, body, created_at}` for provider items).

**`GET items/{id}/attachments`** -> `fixtures/item_attachments_png.json`
```json
{"attachments": [{"id": "…", "item_id": "…", "file_name": "checkout-card.png", "mime_type": "image/png",
  "size_bytes": 521, "source": "local", "upstream_url": null, "added_by": "Android app (test)",
  "created_at": "…", "inline": true, "url": "/api/v1/attachments/<id>/file"}]}
```

**`GET items/{id}/links`** -> `{"outgoing": [{"item_id","link_type","created_at","item_title","item_source"}], "incoming": […], "truncated": {"outgoing": false, "incoming": false}, "totals": {"outgoing": 1, "incoming": 1}, "next_offsets": null}`.
A `[[Wiki link]]` in a body automatically creates an incoming/outgoing `references` link.

**`GET attachments/{id}/file`** -> bytes. Images and PDFs: `content-type: image/png`,
`content-disposition: inline; filename*=UTF-8''checkout-card.png`. Everything else:
`content-type: application/octet-stream`, `attachment; filename*=…`. Also
`cache-control: private, max-age=3600`, `content-security-policy: default-src 'none'; sandbox`.
Unknown id -> `404 {"code":"not_found","message":"attachment not found: NOPE","details":{}}`.

**`POST projects/list`** body `{include_archived?: bool=false, limit?: 100, offset?: 0}` ->
`{"projects": [{"id","name","parent_id","archived","created_at","updated_at"}], "truncated", "total", "next_offset"}`.
No counts or health here.

**`GET projects/{id}`** -> the project object above. **`GET projects/{id}/view`** ->
`fixtures/project_view.json`: `project {id,name,archived}`, `counts {done,total,overdue,waiting}`,
`target_at` (nullable, `"2026-12-28T00:00:00+00:00"`), `days_to_target` (nullable),
`health` (`on_track|at_risk|off_track`), `health_reported` (bool: from an update vs computed),
`updates[]`, `burnup[]` (`{at: "2026-10-23", scope, done}`), `blocking[]`, `next_due[]`,
`tasks[]` (task rows), `notes[]` (`{id,title,updated_at}`).

**`GET projects/{id}/updates?limit=50`** -> `{"updates": [{"id","project_id","author","body","health","created_at"}]}` (`health` nullable).

**`POST tags/list`** body `{offset?: 0}` -> `{"tags": [{"name": "backend", "item_count": 7}], "truncated": false, "total": 4, "next_offset": null}` (counts include archived items; no tag ids).

**`GET graph`** -> `{"nodes": [{"id","title","status","due_at","days_overdue","source","ref","parent_id","waiting_on","is_task","project_id"}], "blocks": [["<blocker_id>", "<blocked_id>"], …]}`.
Edges are `blocks` pairs, not `edges` objects. Nodes include notes and done items, not archived.

**`GET queries/find-items?…`** (POST also accepted, **query string only**) -> `{"items": [Item], "truncated", "total": null, "next_offset", "next_cursor", "has_more"}`. See section 4.

**`POST queries/get-items`** body `{ids: [..≤100], compact?: false}` -> same envelope with
`total` = found; unknown ids skipped; **`tag_ids` always `[]`**.

**`POST queries/search?text=…&limit&offset&source&compact&remote=auto|off|always`** (query
only) -> `fixtures/search.json`: `items[]` (Item + `snippet` with `[term]` marks, `tag_ids` always
`[]`), `truncated`, `total: null`, `next_offset`, `searched_sources[]` (`{name,state,last_sync_age_secs}`),
`remote_hits[]`, `remote_status{}`, `did_you_mean`, `did_you_mean_count`.

**`POST queries/summarize`** body `{group_by: [1-2 of source|project|status|assignee|tag|due_week|created_month|done_week], source?, is_task?}`
-> `{"group_by": ["project","status"], "rows": [{"group": ["Payments revamp","open"], "count": 6, "open": 6, "done": 0, "overdue": 0, "waiting": 0}]}`.
Unknown dimension -> `422 validation`.

**`GET queries/stats?source&days=14`** (days 1..365) -> `{"total": 36, "by_source": {"local": {"total","open_all","open_tasks","done"}}, "by_project": {"<name>": {…}}, "created_per_day": {"2026-11-13": 33}, "done_per_day": {…}}`.

**`GET palette?q=`** -> `{"items": [{"kind", "label", "sub", "href", "id"?, "action"?}]}`. `kind` in
`scope|item|note|tag|project|command`. `href` are **web routes** (`/item/<id>`, `/today`,
`/search?q=%23backend`), commands carry `action` (`"sync-all"`, sub `"Admin"`). No status.

**`GET dates/parse?text=`** -> `{"ok": true, "date": "2026-11-20", "iso": "2026-11-20T00:00:00+00:00", "days_from_today": 7}`
or `{"ok": false, "reason": "“next friday” is not a date I can read"}` (always 200). "next friday"
is not understood; "fri", "tomorrow", "in 3 days", "tomorrow 9am", ISO dates are. UTC based.

**`GET inbox/changes?limit=100`** -> `fixtures/inbox_changes.json`
```json
{"count": 6, "changes": [{"id": 73, "item_id": "…", "item_title": "Reading list", "source": "local",
  "op": "set_body", "actor": "Claude agent (test)", "at": "…",
  "diff": {"body": ["<old>", "<new>"]}}]}
```
`diff` maps field -> `[old, new]`; creation is `{"__created__": [null, "<title>"]}`.
**Every API key counts as an agent**, including the phone's own key (RISKS #2).

**`GET activity/feed?limit&offset&days`** -> `{"has_more": true, "events": [{"id", "item_id", "item_title", "source", "op", "actor", "at", "is_agent", "diff" (nullable), "review" (null|"accepted"|"reverted"), "refused", "needed" (null|"write"|"admin"|"rule"), "revertable"}]}`.
Refused attempts appear as `op: "refused:<op>:<needed>"`, e.g. `"refused:update_item:write"`.

**`GET agents/connected-keys`** -> `{"keys": [{"label","prefix","scope","last_used_at","expires_at","changes_today","changes_week","last_change"}], "toolset": "full", "changes_week", "pending_review"}`.
Lists every non-revoked key **including scope**; readable with a read key.

**`GET agents/rules`** -> `{"rules": [{"rule": "hold_synced_edits"|"hold_deletes"|"agents_create_notes", "label", "enabled"}]}`.

**`GET agents/list`** -> `{"you": "<prefix>", "agents": [{"prefix","display_name","registered_at","last_seen_at"}], "peers": […]}`.

**`GET agents/messages?with_prefix=<prefix>&limit&before_message_id`** -> `{"messages": [{"id","from_prefix","to_prefix","reply_to","body","created_at","acked_at"}], "next_cursor"}`.
**`with_prefix` is required** (422 without it). The all-agents view (`GET agents/thread`) needs admin.

**`GET sources`** -> `{"sources": [{"name","identity","is_remote","items_total","assigned_to_me","last_sync_at","last_sync_age_secs","health","error","unconfigured"}]}`.
`health` in `green|amber|red|grey` (local is `grey`).

**`GET sources/sync-rules`** -> `{"interval_secs": 30, "background_sync": true, "archive_retention_days": 90, "env_var": "NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS"}`.

**`GET saved-views`** -> `{"views": [{"id","name","state": {"tab","group","order","q","showDone","mine","source"}}]}` (only set keys are present).

**`GET pins`** -> `{"ids": ["…"]}`. **`GET priorities`** -> `{"priorities": {"<item id>": "urgent"}}`.

**`GET export`** -> attachment `notesmcp-export-<ts>.json`: `{exported_at, items[] (raw rows: archived, assigned_to_me, body, created_at, done, done_at, due_at, external_id, external_url, id, is_placeholder, is_task, parent_item_id, project_id, snoozed_until, source, title, updated_at), projects[] (archived as 0/1), tags[{id,name}], dependencies[[blocker,blocked]], pinned[], priorities{}}`.

### Creates (spec: queueable offline)

**`POST items`** body `{title?, body?, project_id?, tags?: [names], is_task?: false, idempotency_key?: 1..200 chars}`
-> 200 Item (`fixtures/item_create.json`). Title derives from the first body line when omitted;
neither -> `422 {"field":"title","reason":"must not be empty"}`. Unknown `project_id` -> 404.
Tags auto-created and normalised. Idempotency verified: same key -> same `id`, same
`created_at`, one row; a **different payload with the same key silently returns the first item**;
keys are **global across API keys** (the agent key got the app key's item); keys are deleted
after **24 h** (`record_idempotency_key` drops rows older than one day).

**Follow-ups:** `PATCH items/{id}` body `{due}` (ISO 8601, date, or limited natural language;
`""` clears) -> Item. Repeating the same value is harmless for the value but bumps `updated_at`
and logs another `set_due` in history. `POST items/{id}/priority` body `{level: urgent|high|medium|low|none}`
-> `{"priority": "high"}`; repeatable, not logged. Parent: `PATCH items/{id}` `{parent_id}`.

**`POST projects/create`** body `{name, parent_id?}` -> project object. **Not idempotent**:
same name twice -> two projects (verified, `idempotency_key` ignored). Blank name -> 422.

**`POST tags/create`** body `{name}` -> `{"name": "dup-tag", "created": true}`; again ->
`{"name": "dup-tag", "created": false}` (naturally idempotent by normalised name). Blank -> 422.

### Online-only writes (shapes verified)

| Call | Body | Response |
|---|---|---|
| `POST items/{id}/done` | `{force?: false}` | Item. Repeating re-stamps `done_at`. Blocked -> 409 `blocked_by_dependencies`; note -> 422 |
| `POST items/{id}/undone` | — | Item |
| `POST items/{id}/snooze` | `{until}` future only | Item; past -> `422 {"field":"snoozed_until","reason":"must be in the future"}` |
| `POST items/{id}/unsnooze` | — | Item |
| `POST items/{id}/archive` / `restore` | — | `{"ok": true}` (archive may be 403 `held_by_rule`) |
| `POST items/{id}/duplicate` | `{title_suffix?: " (copy)"}` | new Item |
| `POST items/{id}/pin` / `unpin` | — | `{"pinned": true}` / `{"pinned": false}` |
| `PATCH items/{id}` | `title, body, is_task, due, project_id, parent_id, add_tags, remove_tags, clear_due, clear_project, expected_updated_at` | Item; stale `expected_updated_at` -> 409 `conflict` |
| `PATCH items/{id}/body` | `{body, expected_updated_at?}` | Item |
| `POST items/{id}/body/task` | `{line (0-based), checked}` | Item; bad line -> 422 |
| `POST items/{id}/comments` | `{body}` | provider items only; local -> `400 read_only` |
| `POST links` / `links/remove` | `{from_item_id, to_item_id, link_type: related_to|implements|references|duplicates}` | `{ok, from_item_id, to_item_id, link_type}` / `{ok, removed}` |
| `POST dependencies/add` / `remove` | `{blocker_id, blocked_id}` | `{"ok": true}` (both idempotent); cycle -> 409 `cycle_detected` |
| `POST items/{id}/attachments` | `{file_name, content_base64}` (≤5 MiB decoded) | attachment object |
| `DELETE attachments/{id}` | — | `{"ok": true}` |
| `POST inbox/changes/{id}/accept` / `revert` | — | `{"ok": true}`; twice -> 409 `conflict` "already reviewed" |
| `POST inbox/changes/accept-all` | — | `{"accepted": n}` |
| `POST projects/rename` / `move` / `archive` | `{project_id, name}` / `{project_id, parent_id?}` / `{project_id}` | project / project / `{"ok": true}` |
| `POST projects/{id}/updates` | `{body, health?: on_track|at_risk|off_track}` | update object |
| `POST projects/{id}/target` | `{target: "2027-01-15" | null}` | `{"target_at": "2027-01-15T00:00:00+00:00"}` |
| `POST tags/add` / `remove` | `{item_id, tags}` | Item |
| `POST tags/manage` | `{action: rename|merge|delete, name, new_name?}` | `{action, name, new_name}` |
| `POST archive/delete` (**admin**) | `{ids: [..500]}` | `{"deleted": [...], "skipped": [{"id","reason": "not archived"|"not found"}]}` |
| `POST archive/empty` (**admin**) | `{confirm: "EMPTY ARCHIVE"}` | `{deleted, skipped}` |
| `POST saved-views` | `{name ≤60, state}` (unknown state keys dropped, bad enum -> 422, dup name -> 409, max 30) | `{id, name, state}` |
| `DELETE saved-views/{id}` | — | `{"ok": true}`; again -> 404 |
| `POST agents/rules` (**admin**) | `{rule, enabled}` | `{"rules": [...]}` |
| `POST sources/sync-all/wait` (**admin**) | — | `{"results": {}}` |
| `POST sources/sync-source` (**admin**) | `{name}` | sync result |
| `POST bulk/snooze` / `archive` / `tag` / `apply` | `{query: {find-items filters in the body}, until? / add?, remove? / action}` | `{"matched", "applied", "skipped", "skipped_items", "duration_ms"}` — query based, **no id list**, unknown query keys ignored (RISKS #5) |

## 7. Enums seen

- task `status`: `open | waiting | overdue | done | placeholder`
- priority `level`: `urgent | high | medium | low` (`none` clears; response `null`)
- project `health`: `on_track | at_risk | off_track`
- link `link_type`: `related_to | implements | references | duplicates`
- key `scope`: `read | write | admin`
- source `state` (nav): `ok | stale | failing | not_configured`; source `health` (sources): `green | amber | red | grey`
- change `review`: `null | accepted | reverted`; `needed`: `null | write | admin | rule`
- saved view `tab`: `all|overdue|today|waiting|nodue`, `group`: `project|status|due|none`, `order`: `default|due|priority|title`
- palette `kind`: `scope|item|note|tag|project|command`
- today `recent.kind`: `created|edited|completed|archived` (seen)
- change `op` (seen): `add_item, update_item, set_body, set_due, set_parent, add_tags, mark_done, snooze, archive_item, add_dependency, link_items`, plus `refused:<op>:<needed>`

## 8. Fixture index

All under `fixtures/`. Regenerate with `scripts/capture-fixtures.sh` after
`start-test-server.sh --fresh`; `_seed_ids.json` maps seed keys to ids. Files not produced by
the capture script (they need a state change or a burst) were captured once while probing and
may reference ids from an earlier seed: `item_create`, `item_done`, `item_snooze`,
`item_archive`, `item_patch_due`, `item_priority`, `project_create`, `project_update_post`,
`tag_create`, `tag_create_existing`, `tags_manage`, `links_add`, `saved_view_create`,
`bulk_tag`, `archive_delete`, `sources_sync_all_wait`, `find_items_upcoming_week`,
`error_403_held_by_rule`, `error_403_csrf_blocked`, `error_404_saved_view`,
`error_409_conflict_already_reviewed`, `error_413_body_too_large`, `error_422_attachment_too_large`,
`error_422_bad_order_by`, `error_422_summarize_group_by`, `error_422_tag_blank`,
`error_422_snooze_unparseable`, `error_429` (a wrapper: the real 429 body is plain text).

---

## 9. Answers to the spec's open questions (each probed)

**C1. Health.** `GET /health` -> `200 {"status":"ok"}`, no key, not rate limited, works with
`REQUIRE_AUTH=1`. `GET /api/v1/health` without a key -> `401 missing_api_key`; with a key ->
`{"status":"ready","database":"ok","sources":{},"not_configured":[]}` (`sources` lists remote
sources only). `/healthz` = `/health`; `/readyz` (no key) adds DB and source counts.

**C2. whoami / scope.** Write key: `{"prefix":"dBptRSll","display_name":"Android app (test)","registered":true}`
(after `agents/register`; before it `display_name:null, registered:false`). Read key:
`{"prefix":"_7AAkMjO","display_name":null,"registered":false}`. No scope. Existing way to learn the
scope without writing: `GET /api/v1/agents/connected-keys` (allowed for a read key) lists
`{prefix,label,scope,...}` for every active key; match on `whoami.prefix`. Nothing else exposes
it: `nav/counts` no; `/api/v1/settings/api-keys` needs a browser session (303 to login).

**C3. Idempotency.** `POST items` with a repeated `idempotency_key`: same `id` and `created_at`,
one row in find-items (verified), 200 both times. Different payload + same key -> first item
returned unchanged. Same key from a different API key -> the first key's item. Keys expire after
24 h. `POST projects/create`: no idempotency; same body twice -> two projects. `POST tags/create`:
same name twice -> same tag, `"created": true` then `false`.

**C4. OpenAPI.** Yes: `GET /openapi.json` (OpenAPI 3.1, 169 paths, no key needed), Swagger UI at
`/docs`, ReDoc at `/redoc`. `/api/v1/openapi.json` -> 404. Response schemas missing for the
dict-returning screen endpoints.

**C5. Create fields.** Honoured by `POST items`: `title`, `body`, `project_id`, `tags` (names,
normalised), `is_task`, `idempotency_key`. Ignored silently: `due`, `due_at`, `priority`,
`parent_id` (response had `due_at:null`, `parent_id:null`, view `priority:null`). Due needs
`PATCH items/{id} {"due": ...}`; priority needs `POST items/{id}/priority {"level": ...}`; parent
needs `PATCH {"parent_id": ...}`. Repeating the PATCH twice: same `due_at`, but `updated_at`
changed and history shows two `set_due`; priority twice: `{"priority":"high"}` both times, no
history rows. Harmless for the value.

**C6. Server identity / mode.** `/health` is generic. NotesMCP is identifiable by
`GET /openapi.json` `info.title == "NotesMCP"` (no key) or the `/api/v1/health` shape with a key.
The CLI always builds the aggregator; the non-aggregator `400 not_aggregator` mode only exists in
tests. `GET /api/v1/queries/backend-info` -> `{"backend":"local","identity":{},"is_remote":false}`;
`GET /api/v1/sources/backend-status` -> `{"state":"local","label":"Local · no sync needed",...}`.
No version endpoint.

**C7. Revoked key.** `Authorization: Bearer <revoked>` -> `401 {"code":"invalid_api_key","message":"Token is invalid or revoked."}`;
identical with `X-NotesMCP-API-Key: <revoked>`. `X-NotesMCP-API-Key` with a valid key is fully
equivalent (200). If both headers are sent, a non-empty `Authorization` wins.

**C8. CSRF / cookies / loopback.** A Bearer client needs no cookie and no `X-Requested-With`:
POST/PATCH/DELETE with only `Authorization` + `Content-Type: application/json` succeeded
(seed and probes). The CSRF check (`csrf_blocked`) lives **only in the loopback branch** of
`security/api_key_middleware.py` and only fires when a `Cookie` header is present and the body
is not JSON and `X-Requested-With: NotesMCP` is missing (verified on a `--loopback-trust`
server: `403 {"code":"csrf_blocked",...}`). Precisely, for a phone:
- Over the network (LAN/Tailscale, server bound with `NOTESMCP_WEB_HOST=0.0.0.0`): peer is not
  loopback -> key required; missing -> `401 missing_api_key`; bad/revoked -> `401 invalid_api_key`;
  no CSRF check. Behind a reverse proxy on the same box the peer is 127.0.0.1; set
  `NOTESMCP_TRUSTED_PROXIES` (or `NOTESMCP_TRUST_PROXY_HEADERS=1`) so the right-most
  `X-Forwarded-For` is used; a forwarded header from an undeclared proxy makes the caller "remote".
- Via `adb reverse`: requests arrive from 127.0.0.1 -> **trusted without a key** (actor `local`,
  scope admin) unless `NOTESMCP_REQUIRE_AUTH=1`. A key that is sent is still verified.
- To force the key: `NOTESMCP_REQUIRE_AUTH=1` (verified: keyless loopback -> 401; also skips the
  loopback CSRF branch). `start-test-server.sh` sets it by default; `--loopback-trust` turns it
  off. (Sending any `X-Forwarded-For`/`Forwarded`/`X-Real-IP` without a declared proxy also
  forces the key, verified, but is not a configuration to rely on.)
- `NOTESMCP_DISABLE_GATING=1` disables only the IP/origin/dashboard gate, not the key gate
  (read from `security/middleware.py`; not probed).

**C9. Rate limits.** 600 req / 60 s sliding window per API key on all `/api/v1/*` except
`/api/v1/events`; 429 `text/plain` with `Retry-After`; per-route overrides in section 5
(`sources/sync-all` 10/min is the only one a normal client might hit, and it needs admin).
Polling at the spec's cadence is far below the limit.

**C10. `tasks/statuses`.** `GET /api/v1/tasks/statuses?ids=<comma-separated>`; max 100 ids
(101 -> `422 validation`, field `ids`); empty/missing -> `{}`; returns
`{<id>: {"status","days_overdue","waiting_on"}}` for tasks only; notes and unknown ids omitted;
duplicates collapse. Status values `open|waiting|overdue|done|placeholder`.

## 10. How the test server mints keys (supported route)

`start-test-server.sh` uses the server's own Settings flow, no DB edits and no Python imports:
1. `POST /settings/login` (form `passphrase=<master key>`) -> `notesmcp_session` cookie (303).
2. `GET /settings/security/api-keys` -> the page embeds `name="csrf_token" value="…"` (HMAC of the
   cookie with the master key).
3. `POST /settings/security/api-keys` (form `label`, `scope` read|write|admin, `csrf_token`) -> the
   page shows the token once in `<div class="token" id="minted-token">nmcp_…</div>`.
4. Revoke: `POST /settings/security/api-keys/<prefix>/revoke` (form `csrf_token`).
The JSON twin `POST /api/v1/settings/api-keys {"label","scope","expires_days"}` -> `{"prefix","label","token"}`
needs the same cookie plus `X-CSRF-Token`, and because it sits under `/api/` it also needs an API
key when `REQUIRE_AUTH=1` (chicken-and-egg for the first key), which is why the form route is used.
