# Spec vs real server: risks

Each item: what the spec assumes, what the server really does (with the probe), and the smallest
fix. "Spec" = `claudedocs/android-app-spec.md`. Fixtures are in `fixtures/`. Ordered by impact.

1. **`adb reverse` (and anything on the laptop) bypasses the API key.** Spec 12.1: "Loopback
   bypass does not apply to a phone, so a key is always required." Under `adb reverse` the request
   reaches the server from `127.0.0.1`. With default settings a request with no key got
   `200` on `/api/v1/nav/counts` and a keyless `POST /api/v1/items` succeeded as actor `local`
   (`whoami` -> `{"prefix":"__local__"}`). A supplied key is still checked (bad key -> 401), so the
   app will look fine while its "missing key / revoked key" paths are never exercised.
   Also the server binds `127.0.0.1` by default, so a phone on Wi-Fi or Tailscale cannot reach it
   at all without `NOTESMCP_WEB_HOST=0.0.0.0` (or a reverse proxy).
   Fix (testing): run the server with `NOTESMCP_REQUIRE_AUTH=1` (default in
   `start-test-server.sh`; verified: keyless loopback -> `401 missing_api_key`). Do not rely on
   sending `X-Forwarded-For` (it also forces the key, verified, but is a hack). Spec text: say
   loopback is trusted unless `NOTESMCP_REQUIRE_AUTH=1`.

2. **The phone's own key is treated as an AI agent.** Every API key is an "agent"
   (`cache/_changes.py`: `HUMAN_ACTORS = ("local", "system")`). Evidence: items created/edited
   with the app key appear in `GET inbox/changes` as unreviewed (the seed had to call
   `accept-all`), `activity/feed` marks them `"is_agent": true` (spec 9.11 would draw "AI"), and
   with the rule "Hold deletes and archives by agents" switched on, the app key's archive got
   `403 {"code":"held_by_rule",...}` (`error_403_held_by_rule.json`). The user would review their
   own phone edits in their own Inbox, and the Inbox badge grows with every phone action.
   Fix (server, small): a per-key "person" flag (e.g. `api_keys.kind = 'person'|'agent'`, set at
   mint time, default agent) and treat those prefixes like `local` in the review queue, activity
   `is_agent` and agent rules. App-side there is no clean workaround (auto-accepting would also
   accept real agents' changes).

3. **`POST inbox/changes/accept-all` has no scope check.** A **read-only** key got
   `200 {"accepted": 7}`; single `accept`/`revert` correctly return 403 for it. Also any write key
   can accept its own changes (the agent key accepted change 80 that it made), so "review" is
   bypassable by the agent being reviewed.
   Fix (server): `require_scope("write")` in `accept_all`; refuse accept/revert when the change's
   `actor_prefix` equals the caller's prefix.

4. **`POST queries/find-items` and `POST queries/search` read the query string, not the body.**
   Spec 7.2 says `POST /api/v1/queries/find-items (is_task=false, compact)`. A JSON body
   `{"is_task":false,"compact":true,"limit":2}` is silently ignored: 32 items came back, 26 of
   them tasks. Search with `{"text":"ledger"}` -> framework 422 `loc: ["query","text"]`.
   Fix (app): `GET /api/v1/queries/find-items?is_task=false&compact=true&...` and
   `POST /api/v1/queries/search?text=...` (what the web app does). Server option: reject unknown
   body fields so mistakes fail loudly.

5. **Bulk endpoints are query-based, ignore unknown filters, and are not atomic.** Spec 9.3
   "Selecting rows enables bulk actions". `bulk/*` take `{query: <find-items filters>}`; there is
   no `ids` filter, and unknown keys are dropped. `POST bulk/apply {"action":"complete","query":{"ids":["x"]}}`
   became an unfiltered query, **marked 7 tasks done**, then failed with
   `422 is_task: item is a note, not a task` (done count went 5 -> 12).
   Fix (app): implement selection bulk actions as a loop of single-item calls (well within
   600/min). Fix (server): `extra="forbid"` on `ItemQueryRequest`, refuse an empty query, skip
   notes in `complete`.

6. **"Today", overdue and week boundaries are UTC, not the user's time zone.**
   `services/today.py`, `nav.py`, `tasks.py`, `_shared.py` use `datetime.now(UTC)` and UTC
   midnight. At 00:08 local time (UTC+05:30) on 14 Nov `today/view.date` was `"2026-11-13"`; a task due 17:00 IST
   today was in `rest_of_week`, not `act_now`. Spec 12.3 "show in the device's time zone" will
   then disagree with server-computed `status`, `days_overdue`, `counts.due_today`,
   `nav/counts.today` for up to 5.5 h a day in India (and differently elsewhere).
   Fix (server): compute day starts in `display_timezone` (one helper, `start_of_day`). App
   interim: recompute status/overdue locally from `due_at` and device time for display, keep
   server counts only as hints.

7. **Timestamps are not all UTC, and date input is parsed in UTC.** Spec 12.3: "Times are ISO 8601
   in UTC". `due_at`/`snoozed_until` keep the offset the client sent (`"2026-11-07T17:00:00+05:30"`);
   other fields are `+00:00`. Natural language is resolved in UTC (`"tomorrow 9am"` ->
   `09:00+00:00` = 14:30 IST); `"next friday"` is rejected (422) even though the MCP tool text
   promises it. A raw `+` in a query (`due_after=...+05:30`) silently returns 0 items.
   Fix (app): always send explicit ISO date-times with the device offset (or `Z`), parse every
   timestamp as `OffsetDateTime`, URL-encode query values. Use `dates/parse` only as a preview.

8. **Idempotency keys live 24 hours and are global.** Spec 7.5 relies on "the same idempotency
   key returns the same item". Verified for the happy path (same key -> same `id`, one row). But
   `record_idempotency_key` deletes keys older than one day, so a create whose response was lost
   and that is retried more than 24 h later creates a duplicate. Keys are shared across API keys
   and a different payload under a reused key silently returns the first item (no 409/422).
   Fix (app): UUIDv4 keys; retry promptly on reconnect; if a create is older than ~20 h and was
   ever sent, look it up (find-items `created_after` + title) before resending. Fix (server):
   keep keys 30 days; optionally store a payload hash and return 422 on mismatch.

9. **Project creation is not idempotent; duplicates are allowed.** Spec 12.3 "To verify".
   `POST projects/create {"name":"Dup probe","idempotency_key":"p-1"}` twice -> two projects with
   different ids (`idempotency_key` ignored). Tags are naturally idempotent:
   `tags/create` -> `{"created": true}` then `{"created": false}`.
   Fix (server, preferred): accept `idempotency_key` on `projects/create` reusing the
   `idempotency_keys` table. App interim: before re-sending a queued project, `projects/list`
   and match by exact name (still racy if two devices create the same name).

10. **`whoami` cannot tell scope; there is a two-call workaround.** Spec 5.1 step 3 and 12.4.
    `GET agents/whoami` -> `{"prefix":"_7AAkMjO","display_name":null,"registered":false}` for both
    write and read keys. `GET agents/connected-keys` lists every active key with `prefix`, `label`
    and `scope`, and a read key may call it; matching `whoami.prefix` gives the scope without a
    write attempt. Side effect: any read key can enumerate all keys' labels and scopes.
    Fix (server, tiny): add `scope`, `label`, `expires_at` to `whoami`. App interim: whoami +
    connected-keys at connect time.

11. **Several "online-only writes" in Appendix A need an admin key.** A write key gets
    `403 insufficient_scope (needed admin)` for `archive/delete`, `archive/empty`,
    `sources/sync-all/wait`, `sources/sync-source` ("Sync now"), `agents/rules`, and
    `GET agents/thread`. Spec 9.13/9.14 offer these to a write key.
    Fix (app): show them only for admin keys (scope from item 10); otherwise "Open in browser".

12. **Tag names are missing from most item payloads; two endpoints drop tags entirely.**
    Items carry `tag_ids` only; `tags/list` returns names without ids, so ids cannot be mapped to
    names except through `export`. `queries/search` and `queries/get-items` return
    `"tag_ids": []` for tagged items (find-items returns them). Spec 7.1 `item_tags (tag_name)`
    and the Notes/Search rows need names.
    Fix (server): include `tag_names` in `serialize_item` (or add `id` to `tags/list`) and hydrate
    tags in search/get-items. App interim: take tags from `tasks/view`/`today/view` rows and
    from `items/{id}/view` when a note is opened.

13. **Three error shapes, and 403 is not always about scope.** Spec 12.2 expects
    `{code, message}` everywhere. Observed: domain `{code,message,details}`; gate 401
    `{code,message}` (no `details`); framework `{"detail": [...] | "…", "status_code": n}` for
    422/400/404/413; and **429 is `text/plain` "Too Many Requests"** with `Retry-After`. 403 can be
    `insufficient_scope` or `held_by_rule`; 400 can be `read_only`; 409 can be `conflict`,
    `blocked_by_dependencies` or `cycle_detected`. Revoked and invalid keys are the same
    `401 invalid_api_key`.
    Fix (app): map by `code` first, then status; treat a 404 with `detail` as "route missing"
    (older server); parse 429 without JSON. Fixtures cover each shape.

14. **Comments cannot be added to local items.** Spec 9.5 Comments tab, Appendix A
    `POST items/{id}/comments`. Local item -> `400 {"code":"read_only","message":"item … belongs to
    source='local'; remote items are read-only in v1",…}`; `GET …/comments` returns `[]`.
    Fix (app): show the Comments tab only for provider items. Server: clearer message.

15. **`GET agents/messages` needs `with_prefix`.** Spec 7.2 lists it bare; without the param it
    is a framework 422. The "all messages" view (`agents/thread`) is admin-only.
    Fix (app): list peers from `agents/list`, then fetch per peer.

16. **No archive listing endpoint, and project list has no counts.** Archive (9.14): the web app
    uses `find-items?include_archived=true&limit=500` and filters client-side, so it misses
    archives beyond 500 recent items; "who archived" exists only in `activity/feed`. Projects list
    (9.7): `projects/list` has no counts/health; those come only from `projects/{id}/view` (one
    call per project). Fix (server): `archived_only=true` filter on find-items; counts on
    `projects/list`. App interim: `queries/summarize {"group_by":["project","status"]}` for list
    counts, view on open.

17. **`/health` does not identify the server.** Spec 5.1 step 1. `GET /health` ->
    `{"status":"ok"}` (any server could say that). Identification today: unauthenticated
    `GET /openapi.json` -> `info.title: "NotesMCP"`, or the authenticated `/api/v1/health` shape
    (`database`, `sources`, `not_configured`). There is no app-version endpoint (`info.version`
    is the static package `0.1.0`), and the only server "mode" is the aggregator (bootstrap always
    builds `AggregatorService`). Fix (server): `/health` -> `{"status":"ok","service":"notesmcp","api":1}`.

18. **OpenAPI exists but is untyped where it matters.** Spec 12.4 "To verify": `/openapi.json`,
    `/docs`, `/redoc` are served (without a key, even with `REQUIRE_AUTH=1`). Routes returning
    `dict` have no response schema (`today/view`, `tasks/view`, `items/{id}/view`, `nav/counts`,
    `inbox/changes`, `activity/feed`, ...). Generated Kotlin models would be `JsonObject` for the
    main screens. Fix (app): hand-write those models against `fixtures/`; generate only the rest.

19. **Smaller traps.**
    a. `GET items/{id}`: `blocked_by` lists the items **this item blocks** (inverse of its name);
       `blockers` lists what blocks it.
    b. `items/{id}/view.rendered_body` is HTML with web links (`/item/<id>`); render
       `item.body` Markdown natively as the spec intends.
    c. Repeating the due follow-up is value-safe but bumps `updated_at`, logs another `set_due`
       and (item 2) another Inbox entry; send it only if the value differs. Repeating `done`
       re-stamps `done_at`.
    d. `POST items` silently ignores `due`, `priority`, `parent_id` (spec is right that follow-ups
       are needed; `parent_id` also needs `PATCH`).
    e. Without `compact=true`, list calls return whole bodies; a 7 MiB body was accepted. Always
       use `compact=true` for lists.
    f. `/api/v1/settings/*` without a browser session answers `303` -> HTML login; disable
       redirect following for API calls or the app sees an HTML 200.
    g. Notes, archived and snoozed items report `status: "open"` in `items/{id}/view`; derive
       "note/archived/snoozed" from `is_task`, `archived`, `snoozed_until`.
    h. `days_overdue` is non-zero for done items.
