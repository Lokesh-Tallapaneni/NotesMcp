# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# NotesMCP — Project Rules for Claude

These rules apply to all work in this project. They override default behavior where they conflict.

## Commands

Use `uv` (lockfile committed). CI (`.github/workflows/ci.yml`) runs these gates on ubuntu + windows, Python 3.11/3.12, with pytest as `-n auto` (Postgres skipped on Windows only):

```bash
uv sync --extra dev
uv run playwright install chromium           # once per env; the e2e/UI tests need it
uv run ruff check . && uv run ruff format --check .
uv run mypy                                  # strict; configured via pyproject (packages = notesmcp)
uv run pytest                                # asyncio_mode=auto, --strict-markers
uv run pytest tests/core/test_services.py::test_name   # single test
NOTESMCP_SKIP_POSTGRES=1 uv run pytest       # skip testcontainers Postgres tests (needs Docker; always set on Windows)
NOTESMCP_SKIP_POSTGRES=1 uv run pytest -n 6 --ignore=tests/e2e   # whole suite in parallel: about 80 s instead of about 260 s
NOTESMCP_TEST_DATABASE=postgres uv run pytest -n 6 --ignore=tests/e2e   # the same suite on Postgres (Docker); sqlite_only tests skip with their reason
NOTESMCP_TEST_DATABASE=postgres NOTESMCP_TEST_POSTGRES_URL=postgresql://USER:PASS@HOST:5432/postgres uv run pytest tests/storage   # a hosted Postgres instead of Docker (its user must create databases); one process: Supabase's free plan caps connections at 60
WITH_PROXY=1 WITH_NGINX=1 LONG_POLL=1 bash deploy/smoke.sh       # CI's second job: Docker image, key scopes, Caddy/nginx, agent long-poll (Linux + Docker)
```

Run the app (one binary, `notesmcp`, mode chosen by flag — there are no `notesmcp-web` / `notesmcp-doctor` scripts in `pyproject.toml`):

```bash
uv run notesmcp            # stdio MCP server (what MCP clients spawn)
uv run notesmcp --web      # uvicorn: dashboard + REST + /mcp HTTP + SSE + WebSocket, 127.0.0.1:8765
uv run notesmcp --doctor   # print redacted settings + run migrations, exit
```

Privacy hooks (run once per clone: `sh .githooks/install.sh`) block commits and pushes that carry personal, remote-access or phone details; your own names and hosts go in a local denylist at `~/.config/notesmcp/personal-denylist.txt` that is never committed (see `.githooks/README.md`). `python .githooks/personal_scan.py tree` audits every tracked file.

Claude hooks (`.claude/settings.json`): a PostToolUse hook (`.claude/hooks/ruff-check.sh`) runs `ruff check` after Python edits and feeds failures back; a PreToolUse hook (`.claude/hooks/no_push_to_main.py`) blocks any `git push` that updates main/master (push a branch and `gh pr create`). Both use paths relative to the repo root, so keep the shell's working directory there. There are no per-source live-credential smoke scripts any more (the old `scripts/*_smoke.py` drove the removed single-backend adapters); the sources are tested against fake HTTP servers in `tests/sources/`.

### Android (`android/`)

The offline-first Android client (Kotlin, Jetpack Compose, Room; single Gradle module `:app`, package `app.notesmcp.android`). It is developed in `D:\dev\notesmcp-android` (branch `api/v2`, no git remote); `android/` in this repo is its pushed copy. Its own rules (layering, outbox, Compose, testing, definition of done) are in `android/CLAUDE.md`; read that before changing Kotlin code. Layers under `app/src/main/kotlin/app/notesmcp/android/`: `ui` → `data.repository` → `data.remote | data.local | data.sync | data.outbox`, with `domain` (pure Kotlin) and `core` (depends on nothing), enforced by an architecture test there. `data/remote/Endpoints.kt` lists every server path the app calls.

- **Build/test** (Git Bash, from `android/`, toolchain paths come from `tools/env.sh`): `source tools/env.sh && ./gradlew assembleDebug testDebugUnitTest` (no phone); `tools/phone.sh run <name> | test | logcat`. Android builds normally run on the remote build box, not this laptop.
- **Server contract.** `android/fixtures/*.json` are recorded server answers that the app's unit tests decode. `tests/web/test_android_fixtures_match_the_server.py` and `tests/web/test_android_fixtures_cover_the_app.py` check that every field in each fixture is still in the live route's answer (every fixture an Android test decodes is compared, and one no test reads fails until it is deleted), and `tests/web/test_clients_match_the_server.py` checks that every path in `Endpoints.kt`, with the method each API class sends it with (`tests/web/_android_calls.py`), and every `NM.server` call in `static/api.js` is still a server route. A DTO field the server always sends has no default, so a renamed field fails decoding instead of reading as `"local"` or `""`. A server rename or removal therefore fails here, not on a phone. API changes land on the server and the app together, with no aliases.
- **Syncing the copy.** After Android work, copy the changed `app/` and `fixtures/` files here with LF line endings and remove the ones deleted there; leave `android/README.md`, `android/docs/` and `android/tools/` alone (they keep redacted wording) and never copy the server-access scripts (`tools/remote*.sh`). `android/build/` is local output.

## Architecture

Veloce framework app (`veloceframework`, FastAPI-style: `APIRouter`, `Depends`, `Body`). Version bumps are frequent and tracked in `docs/veloce-papercuts.md` / git log. Layers, outermost first:

- **Entry** — `entrypoint.py` (argparse, event-loop policy, transport) and `bootstrap.py` (`build_service` → `AggregatorService` + `MasterKey`). Both stdio and `--web` call the same `web.app.create_app()`; the only difference is `app.mount_mcp(transport="stdio" | "http")`. Windows: stdio needs Proactor loop, `--web` flips to Selector for psycopg3, so stdio refuses a Postgres database on Windows (`check_stdio_database`, naming `--web` + `--mcp-bridge`).
- **Handlers** — HTML pages live in `web/pages/` (page shells grouped by domain; their data comes from the API) and every JSON route lives in `web/api/<domain>.py`, mounted once under `API_PREFIX` by `web/api/__init__.py` (route paths there omit the prefix; `tests/web/test_route_layout.py` guards it). Page read models (`today/view`, `tasks/view`, `items/{id}/view`, `projects/{id}/view`, `nav/*`, `palette`, `tree`, `record-types/overview`) sit on a module's `ui_routers` under `UI_PREFIX` (`/api/ui`): only the pages and Android read them, and they are never MCP tools (`tests/web/test_ui_prefix.py`). Every API route is *also* an MCP tool unless HTTP-only (Veloce exposes routes through `mount_mcp`). There is no separate tool layer: `mcp_surface.py` only picks the published toolset and checks arguments, and the payload shapers live in `web/serialization.py`. Add an operation once, as a route, and both surfaces get it. `agents/mcp_instructions.py` holds the `serverInfo.instructions` text, passed to Veloce as the app description.
- **Services** (`services/`) — the logic behind the routes, one module per domain (read models for pages, palette, attachments, saved views, project updates, inbox/activity, export, source status, ...). Routes only check scope, parse input, call a service and shape the response; they never touch `agg.cache` (guarded by `tests/services/test_service_layer.py`, which also forbids services importing `web`; `tests/test_layer_imports.py` guards the layers). Conventions for new service code (existing names and result keys are a public API that Android reads, so they change only with an API version): `get_*` for one object, `list_*` for a paged list with filter arguments, `search_*` for text queries, `*_view` for a page read model; a new list answers with `items` plus `next_cursor` (and `total` when it is cheap); return a frozen dataclass or `TypedDict`, not a raw cache row, so a column rename cannot change the API by accident; build this server's URLs from `core/paths.py` (`API_PREFIX`, `attachment_file_url`, `media_proxy_url`, and web pages: `item_page_url`, `project_page_url`, `search_page_url`, `PAGES`, which feeds the palette and the phone tabs), never a literal `/api/v1` (`tests/test_api_prefix_once.py`).
- **Records** — user-defined record types per project, local to this server and not items: tables from `storage/sqlite/migrations/0036_records.sql` behind `cache.records` (`cache/_records.py`, `cache/_record_history.py`); `core/records.py` (type definitions, schema checks, unique-key normalization), `core/record_values.py` (the checks and canonical forms of the datetime, url, email, money and percent kinds; a datetime without an offset is resolved in the server zone by `services/records.py` before validation) and `core/record_model.py` (compiles a type to a Pydantic model and maps its errors to `{path, rule, expected, received, options}`); `services/record_types.py` (an edit takes `renames`, `removed_values` keep or delete, and `expected_version`; values left by a removed field stay in the row hidden, split off by `split_hidden` before validation, and never block a write), `services/records.py` (writes, reference checks, upsert) and `services/record_reads.py` (compact rows, limits, size cap); routes in `web/api/records.py`, these of them MCP tools: `create_record_type` and `update_record_type` (an agent defines and changes types; `PATCH /record-types/{id}` takes `definition`, `mode` or `archived`), `list_record_types`, `get_record_type`, `find_records`, `write_record`, `bulk_records` (the last in `services/record_bulk.py`); a record is linked with `create_link`/`delete_link` `from_record_id` and commented on with `write_comment` `record_id`); the evolve side (persisted violations, version history, the rejected-write log) is `cache/_record_history.py`, `services/record_history.py` and `web/api/record_history.py`; the pages are `web/pages/records.py`, `templates/recordspage.html` and `static/records.js` fed by `services/record_pages.py` (its `search_records` also feeds a Records group on the search page through `/api/v1/record-search`; web first; Android reads and writes records through a form built from the type definition, see `claudedocs/ui-declutter-plan.md` R14). Design and stories: `claudedocs/record-schemas-design.md`, `claudedocs/record-schemas-spec.md`. `tests/mcp_server/test_listing_budget.py` caps the `tools/list` size.
- **Item ids** — every item gets a server-wide number when first stored (`item_numbers` and the counter `item_number_next`, migration 0070, taken in `cache/_item_numbers.py`, never by a trigger since `db copy` copies tables verbatim; a number is never reused). An item's `ref` is how people quote it: a source's own number through `ProviderSpec.item_ref` (GitHub `repo#42`, Azure `AB#1234`), else `#123` (`aggregator/_row.item_ref`); `item_ref_pattern` maps a typed ref back to an `external_id` LIKE pattern. Search reads `#123` as a number and `name#42` as a source ref (`core/search_query.py`; a tag made only of digits is `tag:123`). `#123` in a note links to that item when it exists (`services/markdown.py`, `find_item_ids_by_number`); the item view also answers `item_refs` (quoted number to item id) so Android links only real items and opens them without having saved them (`LocalItemRefs`); Android stores `ref` (Room v10) and shows it on rows and the item page.
- **People and mentions** — a project's people (`project_people`, `cache/_project_people.py`) are listed by each source that declares `Capability.PEOPLE` (`PeopleSource.list_people`) and refreshed on sync; a local project keeps its own list. `services/people.py` answers `GET /api/v1/projects/{id}/people` (`can_assign`, `can_add`, `note`), which feeds the assignee picker and the `@` suggestions on the web (`bodyeditor.js`) and Android. An assignee is a person's id; a mention is stored as `@[Name](person:id)` (`core/mentions.py`), indexed in `item_mentions` for `mention:<name>`, and each source writes it as its native mention so the source notifies. Design: `claudedocs/people-picker-and-mentions-design.md`.
- **Agent sessions** (`agent_sessions/`) — agents NotesMCP runs as long-lived processes in `--web` mode: `runtimes/` (one folder per runtime, `<name>/spec.py` declaring a `RuntimeSpec` as `SPEC` plus `<name>/runtime.py`, found by `runtime_registry.py` the way sources are, so a new runtime is a new folder; shared plumbing in `runtimes/_*.py`; Claude Code over stream-json, Codex over its app-server WebSocket, Hermes over ACP, OpenCode over its own HTTP server and event stream, isolated from the person's OpenCode config, data and saved permissions by `runtimes/opencode/isolation.py` and refused at start when it would not ask; every runtime passes `tests/agent_sessions/test_runtime_conformance.py` against a fake in `tests/agent_sessions/fakes/`, and `test_runtime_folders.py` keeps the folders apart), `managed.py` (one agent's dispatcher over its conversations: each conversation (a chat) runs its own runtime process with its own session (`agent_chat_sessions`, migration 0071; state folder `<agent>/<chat>`), at most `agent_conversations_at_once` at a time (the least recently used idle one is stopped to make room, else the chat waits and shows as waiting for a free slot) and stopped after `agent_conversation_idle_minutes` idle, both in `app_settings` through `conversation_limits.py` and read live; a conversation started "remembering" forks the latest session where the runtime declares `RuntimeCapability.FORK` (Claude Code `--fork-session`); per turn: frame the message, run the turn in a thread, send the answer back, retry a hung turn once, pause a pair after `pair_limit` replies; Stop this answer interrupts a runtime that declares `RuntimeCapability.INTERRUPT` and keeps its session and the partial answer, and stops the session otherwise; a runtime that declares `RuntimeCapability.SWITCH` lists the provider's models and takes a new mode or model without a restart, others restart resuming the session), permission modes answered in one place for every runtime that asks before a tool (`runtimes/_permissions.py`; `RuntimeSpec.asks_before_commands` is False where the provider runs commands without asking, and the UI says so; in "ask" mode, offered only by a runtime that declares `RuntimeCapability.ASK`, a tool call the mode does not settle waits in the chat for the person's Allow or Deny, carried as `asking` on the turn's progress and answered at `POST /agent-chats/{id}/asks/{ask_id}`, refused after 30 minutes or on Stop, and the wait does not count against the turn's cap; a waiting ask shows on the chat's row, in the Agents badge and as a notice on other pages), `supervisor.py` (one worker per agent, the one-server claim, start/stop/restart/resume; while a conversation runs it reads each process tree's CPU and memory every 2 s with psutil (`usage.py`) and publishes `agent_usage` live events), `listen.py` and `channel.py` (`notesmcp agent listen|channel` for sessions you run yourself). Rows in `cache/_agent_sessions.py`, logic in `services/agent_sessions.py`, routes in `web/api/agent_sessions.py` (a person's admin key; any admin key may create an agent, but full access and changing or deleting one only from this computer, `LocalOnlyError`). Groups of agents (`agent_groups`, each with many conversations) and new conversations are `services/agent_conversations.py`, the Agents | Groups read models `services/agent_conversation_views.py`, routes `web/api/agent_conversations.py`, the web lists `static/agentdirectory.js`. Chats sit on the agent inbox: `services/agent_chats.py` (sending, routing, Approve each / Auto, the queue, status derived from inbox rows and turns, never stored) and `services/agent_chat_views.py` (the page read models), `services/agent_chat_access.py` (who may read chats; how members and authors are named) and `services/agent_chat_search.py` (search and conversation names); agent messaging (register, send, receive, history) is `services/agent_messaging.py`; every public agent service takes `agg`, never the bare cache, and the reads they share on the cache they hold are `services/_agent_reads.py` (guarded by `tests/services/test_service_layer.py`); pausing and resuming has one rule, `agent_chats.resume_chat`, routes in `web/api/agent_chats.py`, the page `static/agentchats.js` (its wording and small markup in `static/agentchatwords.js`; agent dialogs stay in `static/agentsessions.js`); while a turn runs each runtime reports text, thinking and steps, and `agent_sessions/progress.py` sends them as `agent_progress` live events at most every 200 ms, keeping only the step list once the turn ends. Helpers an agent starts are steps too (`kind: helper`, their own tool calls carry `parent`), folded under the helper on the web and Android: Claude Code runs them inside the turn (`CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1`, ended by `task_notification`, stopped with the turn, a helper's tool question names it), a turn that ran helpers and then hit a time limit is not tried again, steps still running when a turn ends read stopped, and output Claude prints after a turn is dropped (a question in it denied) so it never answers the next one; Hermes over ACP always runs helpers in the background and its step reads "Started a helper"; the result arrives as a turn Hermes runs on its own when the next message comes, which the runtime cuts off at that turn's end (`usage_update` then `config_option_update`) into `TurnResult.earlier`, posted as its own message before the answer. Android's Agents screen shows the same chats and reads the live stream while open (`data/remote/LiveEvents.kt`, `data/sync/LiveConnection.kt`). Design: `claudedocs/agent-sessions-design.md`, `claudedocs/agent-chats-design.md`; `scripts/agent_sessions_live.py` checks the real runtimes.
- **Aggregator** (`aggregator/`) — `AggregatorService` fans reads/writes across enabled sources; owns per-source locks, on-access sync, bulk ops, SSE event bus, background sync. Contracts with sources live in the provider SDK `providers/` (`contract.py`: `SourceProvider` and the capability Protocols; `base.py`, `kit.py`, `sync.py`: what a source builds on); the aggregator's own source card is `aggregator/source_card.py`; typed errors are in `core/errors.py`.
- **Sources** (`sources/`) — one folder per provider (local, github, notion, azure, todoist, and blob for dropbox/s3/gdrive): `spec.py` (its `ProviderSpec` as `SPEC` or `SPECS`, importing nothing heavier than the registry), `client.py` (HTTP) and `source.py` (a `BaseSource` subclass). `registry/discovery.py` finds the folders, so a new provider is a new folder and nothing else (an installed package can add one through the `notesmcp.providers` entry-point group, naming a module that declares `SPEC` or `SPECS`; read only with `NOTESMCP_PLUGINS=1`, it runs in-process with the same scoped context, cannot reuse a built-in name or short code, and a plugin that fails to load stops startup by name); the folder `__init__.py` stays empty and no provider imports another (`tests/providers/test_provider_folders.py`). A frozen build keeps the scanned folders through the hooks in `_pyinstaller/`. Every source writes into the unified cache; there is no single-backend mode (`storage_backend=<name>` only picks which sources are enabled).
- **Hooks and scheduled jobs** (`hooks/`) — what runs after a sync, and housekeeping on a timer. The source's `SourceStore` writes each synced change into the change log in the same transaction as the item (ops `sync_create`, `sync_update`, `sync_complete`, `sync_reopen`, `sync_delete`; actor `source:<name>`, shown in History as "Changed in Todoist" and never in Review), and records what each write changed (`core/sync_changes.py`: created, updated with a diff, completed, reopened, deleted, newly assigned); `SyncCollaborator` takes those changes after the run and `aggregator/hook_runner.py` runs the matching hooks in the background, each with a timeout, so a hook never fails or delays a sync; every hook or job failure is counted by name in `/metrics` (`notesmcp_hook_failures`, `notesmcp_job_failures`). A hook is one file in `hooks/` declaring a `HookSpec` with `@on_sync`, or `@on_source(connected=...)` for a source being connected or disconnected in Settings, or `@on_body_changed` for a body written through this server (these run inline, before the write returns, each with a timeout; a failure is logged and never fails the stored write) (found by `hooks/discovery.py`; `aggregator/hook_runner.py` runs them); it gets a `HookContext` (reads, live updates, the change log, wikilinks), never the cache (`tests/test_layer_imports.py`). Built-ins: `assigned_delta`, `wikilinks`, `ui_refresh`, `sync_on_connect`, `wikilinks_on_write` (the links of an edited body, stored before the edit returns) (a newly connected source syncs on a tick that starts at once). A scheduled job is a file declaring a `JobSpec` with `@every(minutes=..., hours=...)`; `aggregator/scheduled_jobs.py` runs due jobs on the background tick beside the syncs, each with a timeout, and keeps its last run in `app_settings` (`job_last_run:<name>`) so a restart does not rerun it early. A job gets a `JobContext` whose `Maintenance` callables keep the server's retention settings. Built-in jobs: `deliver_webhooks` (every minute, and at once after a change; see below), `purge_archived` (10 min), `prune_change_log`, `purge_idempotency_keys`, `prune_record_failures`, `prune_agent_messages` (hourly), `refresh_planner_stats` (6 h; SQLite statistics, nothing on Postgres), `check_updates` (every 15 min; a packaged build checks daily and a headless one installs at `update_hour`, see `desktop/updates.py`); writes no longer prune (the record-failure cap per project stays inline, it bounds a client's bad writes). Switch a hook or job off with `[hooks] name = false` in `config.toml` or `NOTESMCP_HOOKS_DISABLED`.
- **Outbound webhooks** — Settings › Webhooks (person admin key only) points the change log at other sites: `cache/_webhooks.py` (`webhooks` with a cursor into `item_changes`, `webhook_rules` with its conditions and its cursor into `record_events`, `webhook_attempts` as queue and call log), `aggregator/outbound_webhooks.py` (queue the events after the cursor and move it in one transaction, sign with HMAC-SHA256, POST with no redirects to the address checked by `security/public_url.py`, retry after 1, 5, 15 and 30 minutes, turn a webhook off after 10 failures in a row), `core/change_log.py` (op to event), `services/outbound_webhooks.py` and `web/api/outbound_webhooks.py` (HTTP only). Pruning keeps the change-log rows a webhook has not read. Delivery is at least once and, after a retry, not in log order; receivers dedupe by `X-NotesMCP-Delivery`. A run sends batches of 32 until none is due or a minute passes, and a send gets 15 s in all. `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1` allows a LAN or loopback receiver.
- **Automations** — Settings › Automations: a person's channels (templated requests, secrets in the credential store under `automation-channel:<id>`) and automations (events, joined conditions, a Jinja message, a channel, a cursor into `item_changes` and one into `record_events`) send messages when things happen. `cache/automations.py` (`AutomationStore`: `automation_channels`, `automations`, `automation_runs` as queue and history, migration 0090), `core/automation_events.py` (triggers, their template fields, change to events), `services/automation_templates.py` (Jinja `ImmutableSandboxedEnvironment` with time, size and range limits; secrets render as markers filled only at send time), `aggregator/event_context.py` (both logs' events with their template values and the facts rules read, shared with webhooks; `who.name` as `NM.actorName` names it), `services/automation_channels.py` (presets, the request, test), `services/automations.py` (save, preview, backtest, describe) and `services/automation_delivery.py` (queue, fold bursts over `per_minute`, send through `aggregator.outbound_webhooks.send_request`, retry); the aggregator cannot import services, so `bootstrap.py` plugs delivery in with `agg.use_automation_runner` and the `deliver_automations` job runs it. Routes `web/api/automations.py` (four MCP tools; channels, turning on, runs and describe are HTTP only and need a person's admin key), page `static/automations.js`. An agent writes drafts only. Turning one on moves its cursors to the end of both logs, and only enabled automations hold back change-log pruning. An automation can ask an agent instead of sending a message (`automation_agents`, `automation_agent_runs`, migration 0093, `cache/automation_agents.py`): `services/automation_agent_runs.py` queues a run per matching change, waits for the person ("ask me first", skipped after 24 h) or starts it, one run at a time per item and at most `per_hour`, and drops changes a run made (`without_run_changes`) so a run never starts another; the server's `Supervisor.also_run` loop moves runs on. A started run is an ordinary agent chat whose post carries the prompt; `services/automation_run_views.py` builds the Runs list, a run and an automation's 14 days, routes `web/api/agent_runs.py`, page `static/agentruns.js` (Agents › Runs), live event `agent_run`. Android shows the same Runs tab, run page and overview (`AgentRunsList.kt`, `AgentRunScreen.kt`, `AutomationScreen.kt`) and a notice for a waiting run; creating and editing automations stays on the web. Design: `claudedocs/automations-design.md`, stories `claudedocs/project-playbooks-pipelines-stories.md` §0a.
- **Joined conditions and record events** — automations and webhooks check one format, `{match, groups: [{match, rules: [{field, op, value, record_type}]}]}`: `core/rule_fields.py` (the fields, operators per kind, typed comparison), `core/conditions.py` (checks on save by rule path, `holds`, `from_flat` for conditions stored before them), `services/rule_conditions.py` (what they name must exist; the catalog), `static/rulebuilder.js` (the one editor both pages mount). A field that is not there never matches, whatever the operator. `record_events` (`cache/_record_events.py`, migration 0091) is the log they read for records, apart from History's `record_changes`: a row outlives its record and no per-record cap drops it; a deleted record's values stay no longer than some reader that asked for record events has still to read them (cleared at once when none has, else by the hourly prune or at startup). A type edit that erases a field's values drops the calls waiting about its records and moves the `record_values_erased` mark (`app_settings`), so a pass that read the log before it queues nothing. Delete a record through `record_changes.delete_logged`, which logs it.
- **Adapters** (`adapters/`) — the shared HTTP base (`http_base.py`, `http_errors.py`) and the blob store bases (`adapters/blob/store.py`, `http_store.py`) providers build on. `adapters/sqlite/` and `src/notesmcp/operations/` hold only stale `__pycache__`; do not put new code there.
- **Core** (`core/`) — models, errors, ids, clock, records. Must not import from adapters / web / mcp.
- **Unified cache** (`cache/unified.py`) — (agent messaging, chats, groups and sessions are their own repository, `cache.agents` (`cache/agents.py`, `AgentStore`), and records theirs, `cache.records` (`cache/records.py`, `RecordStore`, rebuilt per fenced copy and read snapshot so it keeps their fence and database), over the same database and blocks; a new domain is a repository on `cache._host.CacheRepository`, never a new mixin, and the remaining mixins move when their domain is next reworked (`tests/cache/test_cache_domains.py`)) one database holding all sources' items plus credentials, api_keys, app_settings, agent messaging and search: a SQLite file, or Postgres 16+ when `NOTESMCP_DATABASE_URL` names one. The cache talks to the `Database` contract (`storage/contract.py`) that `storage/sqlite/driver.py` and `storage/postgres/driver.py` implement (migrations in each driver's `migrations/`, the runner in `storage/migrations.py`, search in each `search.py`). Writes run on one writer connection (`transaction()`, `@writes`); each read outside a block borrows its own reader connection, so another request's open cursor never pins the snapshot a read sees. On Postgres one server holds the database (an advisory lock); with `NOTESMCP_DATABASE_HANDOFF_WAIT_S` set on both, a server started beside the running one (Render starts the new instance before it stops the old) asks it to hand over: the holder answers writes with `DatabaseBusyError`, stops its timed work, releases the lock, and never takes it back: if the newcomer goes away without it, `serve_web` exits with an error so the host restarts it with fresh state (`storage/postgres/driver.py`, `wait_until_abandoned`); `notesmcp db copy` (`db_copy.py`, `storage/copy.py`) moves everything between the two. `tests/storage/test_schema_parity.py` keeps the two schemas the same, so a new migration lands in both.
- **Security** (`security/`, `credentials/`) — master key (env → `master.key` file → generated) encrypts credentials (Fernet); API-key middleware gates `/api/v1/*` and `/mcp` (loopback bypasses); `NOTESMCP_DISABLE_GATING=1` is the lockout escape hatch. In internet mode `serve_web` opens a second loopback listener on `public_port` wrapped in `security/public_listener.py` (`mark_remote`): every caller there is remote whatever its peer or forwarding headers; tunnels and Caddy (`desktop/caddy.py`, own domain) connect only to it. A key may be fenced to projects and action groups: `security/actions.py` (groups, `SERVER_WIDE`, `actions_for`) and the actor's `Fence` (`core/fence.py`); every read goes through `UnifiedCache.get_fenced_copy` via `aggregator/caller_cache.py`, writes through `write_gate.project_for_write` / `require_project`, MCP lists and REST calls through `mcp_surface._tool_allowed` / `_require_route_action`. Sign-in can ask for a second step: a code from an authenticator app (TOTP, `security/totp.py`) or a one-time recovery code; the secret is encrypted with the master key and a code is good once (`security/two_step.py`, `services/two_step.py`, Settings › Sign-in, `/api/v1/settings/sign-in-codes`). The phone app signs in with the password and a code at `POST /settings/login/phone` (only when both are set up; one answer for a wrong password or code) or with the Settings QR code; either way a phone key may be admin ("Let this phone run agents"), and the app then always locks (screen lock, or the app's own PIN where the phone has none). `notesmcp --reset-password` also turns codes off. Settings › Phone (`static/phonetab.js`, `services/connect_phone.py`) makes a key per QR code and lists the phones by the name the app sends (`PATCH /api-keys/current`, `api_key_devices`, migration 0092); its card keeps one layout in every state (`tests/e2e/test_connect_ai.py` measures it), and API keys leaves phones out. A new `items` query in `cache/` must be fenced or listed in `tests/cache/test_fenced_cache.py`, a new route belongs to an action group or `SERVER_WIDE` (`tests/security/test_actions.py`), and `tests/web/test_fenced_key_leaks.py` walks every route as a fenced key.

Source selection: `NOTESMCP_SOURCES` (comma list; unset means every registered source). The retired `NOTESMCP_STORAGE_BACKEND`, `NOTESMCP_POSTGRES_URL` and `NOTESMCP_POSTGRES_POOL_*` stop startup naming their replacement (`_RetiredSettings` in `config.py`). Config precedence: defaults → `<config dir>/config.toml` (`NOTESMCP_CONFIG_DIR`, beside `master.key`; a bad file is a `ConfigError`) → `.env` in the working directory → `NOTESMCP_*` env. Tests never read the developer's `config.toml`; the `config_toml` fixture turns it back on.

Calendar days (today, overdue, due today, week starts, per-day counts, dates without an offset) are decided in `NOTESMCP_TIMEZONE` (default: this computer's zone, UTC when it cannot be found) through `LocalDay` (`core/clock.py`; `agg.local_day`, on the injectable clock). Don't compute days from `datetime.now(UTC)`: read models take `now = local_day.now()`, SQL gets UTC boundaries from `local_day.start_of(date)`, and `parse_when` / `require_when` need `day=`.

Single process, single worker by design (SQLite WAL + in-process `asyncio.Lock`s and `WakeRegistry`). Stdio sessions may still open the same SQLite file beside `--web`; only one process per database runs the timed syncs and scheduled jobs (`Database.claim_background_work`: a lock file `<db>.background.lock` on SQLite, the server's advisory lock on Postgres), asked again on every tick so another takes over when it ends, and the others run only syncs asked for in them.

### Tests

`tests/` mirrors `src/`. New remote sources must pass `tests/sources/_conformance.py` (`SourceConformance`); `tests/adapters/_conformance.py` is kept only for the legacy Postgres adapter. Handler tests under `tests/mcp_server/` and `tests/web/` drive the real app via Veloce's `TestClient` (loopback, so the API-key gate is bypassed).

`docs/` and `claudedocs/` are gitignored (local design and review notes, never pushed); test data lives in `tests/data/`, and the operator guide to keys, exposure, backups and limits is `deploy/operations-safety.md`.

UI pages follow `claudedocs/typography.md` (Inter + JetBrains Mono); use tokens, not literal fonts, sizes or colours. The live design system is `web/static/ds.css` (used by `shell.html`); `app.css` and `base.html` no longer exist, so every page uses `ds.css`.

## UI Rules (web and Android)

These apply to every page and screen and to the Android app (`D:\dev\notesmcp-android`, which has the same rules in its own CLAUDE.md). Background and evidence: `claudedocs/design-intent.md`; the shared decisions: `claudedocs/ui-declutter-plan.md`. A change to one of these patterns lands on both surfaces in the same piece of work, or the plan records why not.

- **Rows show only what differs from the default.** The source tag appears only with two or more enabled sources (`NM.srcTag`). A row shows at most two tags then "+n" (`NM.tagLine`); Today rows show none. Due or overdue text comes first and is never the part that gets truncated.
- **Nothing empty is drawn as a section.** A section with no content is hidden; a page with nothing at all shows one empty state. No heading plus "Nothing here" sentence.
- **Titles are plain text.** Use `NM.title()` for every item title in a row, list, palette or card, so `[text](url)` shows `text`. Never `NM.esc(title)` alone.
- **Change history is sentences.** Use `NM.diff` (never field names, `__created__`, ISO timestamps or raw `old -> new`). New fields get a sentence in the formatter, with a test.
- **Toasts name the action and the item** ("Completed: Pay rent", "Added to Inbox: Buy milk") and keep Undo. Do not write "1 item updated".
- **One primary add per screen, and it never covers content.** The floating + is hidden where adding is not the main action (item, notes, which has its own New note button, records, which have New record, tags, which have New tag (on Android also projects, which have New project; the web's + there is New project itself), map, insights, sources, settings, welcome, search, review, agents, activity, archive); lists reserve space for it.
- **Phone first screen:** the first list row starts in the top third; tabs stay on one line (scroll sideways, never wrap); no table header on phones.
- **Phone navigation** is up to four chosen tabs + Menu on both surfaces (Today, Inbox, Tasks, Notes until changed; hold the bar or use Settings › Appearance; one choice on the server, `/settings/phone-tabs`, in the Menu's order); Menu holds every other page, Search is a header icon (`tests/web/test_phone_tabs.py`; Android `PhoneBarTest`).
- **Highlight must be visible.** Hover and selection tint at least 1.3:1 against the surface; the J/K cursor row has a visible bar; every `:hover` rule sits inside `@media (hover: hover)`.
- **Targets and sizes:** at least 24x24 CSS px (48 dp on Android) including checkboxes, toggles and remove buttons (enlarge the hit area, not the drawn size); selects share one height token; motion uses `--t-*` tokens, never `transition: all`.
- **Repeated events collapse.** More than three identical events in a row are one line ("6 items created", `NM.groupRepeats`); never group changes that can still be undone.
- **A form with typed values asks before it closes** ("Discard your changes?"; web `NM.askBeforeLeaving`, Android `DiscardDialog`), and a record edit sends only the fields that changed (`tests/e2e/test_record_edits_keep_data.py`).
- **Destructive actions confirm and name the count** ("delete 5 items for good?"). A permanent delete is never one tap.
- **A lasting status is a slim one-line chip** (offline, syncing), not a full-width block, and it must not push the page title.
- **Read-only settings look like information**, never like a selectable control.
- **Every Review row has Keep and Revert**, and both offer Undo; on Android a swipe right keeps and a swipe left reverts (`tests/e2e`, Android `ReviewRowActionsTest`).
- **A choice list marks the picked row in the accent tint with a bar** (`.choices` / `.choice`), in Settings, in dialogs and in first-run setup. A chosen option is never told only by its radio.
- **Activity's filters (Who and kind of change) are on the web only:** the Android screen is a plain list of the latest changes; add both filters there together, with the same words, when it gets one.
- **A page's view lives in its address** (Tasks and Upcoming views, filters and grouping), so Back, a reload and a shared link keep it.
- **Settings: one title per section, each row is label, help, control.** A form saves only once something changed (`form[data-save]`), unsaved work shows a dot on its section and survives a look at another one, and rare actions on a row (a key, a webhook) sit in its ⋯ menu. Below 840 px Settings is a list of sections, each on its own page with a back link; those are plain buttons, not tabs (`tests/e2e/test_phone_settings.py`, `tests/e2e/test_settings_groups.py`).
- **Toasts:** web toasts stack up to three because each Undo targets its own item; Android shows one at a time, so the + button must never sit over a toast.
- **Long content never widens the page.** Rendered markdown uses the shared `.md` class; titles in table cells wrap; `select.field` is capped at 320 px (a percentage does not cap a select).
- **Projects are named by path** ("Data › API") in every picker (`NM.projectOptions`), since sibling names repeat.
- **Fonts are self-hosted.** No template or page policy names a third-party font host (`tests/web/test_self_hosted_fonts.py`).
- **Archiving a project asks first and restore offers Undo; two active sibling projects never share a name** (the server answers 409; `tests/web/test_project_names_and_restore.py`).
- **Every write route rejects a wrong JSON type with a 4xx, never a 500** (`tests/web/test_every_write_route_validates.py` walks the OpenAPI schema; a new route is covered automatically).
- **The Tree reads `/api/ui/tree` one level at a time, never the whole graph** (`tests/web/test_render_budgets.py`); **Tasks search runs on the server** with `tasks/view?q=` (`tests/services/test_tasks_search.py`).
- **A search, filter or reload never moves the page.** A list change that replaces a screenful swaps in one pass (no fading rows left beside the new ones, NM.ROW_ANIM_MAX), the old list dims in place while the server answers, notices that depend on the data (such as a cut-off note) sit below the list, never above it, and a phone header keeps its actions on their own row so the length of a count line cannot wrap them (`tests/e2e/test_rows_by_id.py`, `tests/web/test_interaction_rules.py`, `tests/web/test_render_budgets.py`).
- **Pictures in notes show on both surfaces, and only this server touches other sites.** A web image in a note loads through `/api/v1/media?url=` (public addresses only, redirects re-checked, PNG/JPEG/GIF/WebP by magic bytes, 5 MB; `NOTESMCP_REMOTE_IMAGES=0` turns it off) and `attachment:<id>` embeds or links an attachment; the browser and the phone never contact a third party, and a picture that cannot load becomes a link. Never fetch a user-supplied URL without that guard (`tests/services/test_remote_media.py`, `tests/web/test_media_route.py`, `tests/web/test_markdown.py`; Android `MarkdownImagesTest`).
- **Tabs pick what you read, a segmented control picks how it is shown.** Switching between parts of one list (Tasks views, Activity and History "Who", Projects Active or Archived, Search scope) is an underline tab strip; grouping, view mode and range are segmented controls (`tests/web/test_interaction_rules.py`).
- **A count badge means "needs you".** Inbox, Review and Today carry one; Tasks and Notes do not (`tests/web/test_shell_declutter.py`; Android `badgeCount`).
- **A toast never hides the last row.** While one shows, the page keeps room under its content (`--toast-clearance`), and on a phone it sits left of the + button (`tests/e2e/test_toast_room.py`; Android `ToastClearsLastRowTest`).
- **A page switch costs as few round trips as it can.** A value every page needs rides in the shell (the `server-zone` meta, like the source names), a list request returns what its rows need (`find-items?with_status=true` carries the statuses), and nothing waits on a request it does not use. At 200 ms a round trip, Upcoming went from about 1.16 s to 0.61 s this way (`tests/e2e/test_page_switch.py`, `tests/web/test_find_items_with_status.py`).
- **A page that is left frees its connections.** The live stream closes and its leader lock is released on `pagehide` (reopened on a back/forward-cache `pageshow`); a frozen page that kept it held one of the browser's six sockets for a minute, and six such pages made every new page wait about 50 s (found in a Chrome net-export; `tests/e2e/test_live_stream_release.py`).
- **Motion uses the shared tokens, moves only transform and opacity, and every motion has a reduced-motion rule.** A tab strip or segmented control slides one persistent indicator (`NM.ink`; a strip opts in with the class `ink`); a list enters from the side of the tab you chose, only on a tab switch, never on a reload or while typing in a filter; every dialog leaves through `close()` with a short exit (the command palette is `data-instant`: it is used many times a day); and a list older than 30 seconds is refreshed in the background when you switch to it, so a switch never shows old rows. Decisions and the frequency budget are in `claudedocs/motion-audit.md` (`tests/e2e/test_motion.py`, `tests/web/test_interaction_rules.py`).
- **Same event, same words on both surfaces.** When you add or change user-visible wording, change the web helper and the Android string in the same piece of work.

These are enforced by `tests/web/test_interaction_rules.py`, `tests/web/test_shell_declutter.py`, `tests/web/test_markdown.py` and `tests/web/test_ds_helpers.py` (Node harness); extend those tests when adding a rule, do not just edit this list.

## Implementation Approach

- Talk less and keep updates concise.
- Think out loud when reasoning affects implementation direction, tradeoffs, or risk.
- Before writing code, inspect the nearest similar implementation in the same component.
- If the implementation pattern is unclear, search the codebase for the closest existing production example and follow that pattern before creating new code.
- Use the closest existing production code as the primary template, not a made-up fresh design.
- Prefer extending an existing module, service, hook, component, processor, or utility over creating a new parallel abstraction.
- Do not introduce a new pattern if the surrounding code already has a clear one.
- Match the folder and file organization already used by the local feature area.
- Keep files near the feature they belong to; do not move code into shared folders unless it is truly reused.
- Do not create a generic `utils` helper for one caller.
- Extract shared code only when there is real repeated usage or a clear boundary that already exists in the codebase.
- Prefer feature-local reuse first, then repo-level shared reuse if multiple features already depend on the same behavior.
- Reuse existing naming, argument order, return shapes, error handling, and test style from the closest comparable implementation.
- If an existing abstraction is close but imperfect, prefer improving it over creating a second version unless doing so would create risk for current consumers.
- Do not duplicate business logic across layers. Keep each responsibility in its owning layer.
- Follow the existing folder ownership of the repo:
  - business logic stays in the business-logic layer
  - transport and controller code stays thin
  - UI rendering stays separate from data fetching where that pattern already exists
- New abstractions require justification. If the same change can be made by extending an existing module clearly, do that instead.
- If multiple local patterns exist, follow the one used nearest to the files being changed unless there is a clear reason not to.
- If you intentionally choose a different pattern, state the reason explicitly.
- Before implementing, verify the latest local code, contracts, docs, and nearby patterns instead of relying on memory.
- If the work depends on current external behavior, APIs, specs, or requirements, verify the latest source of truth before implementing.
- When planning or implementing, look for related improvements that materially help the product, workflow, business logic, or maintainability, but recommend only options that are feasible within the current architecture and scope.
- Think twice before recommending an improvement to the user: prefer the most feasible option, not the most idealized one.

Code style rules live in `.claude/rules/code-style.md`; packaging/release rules in `.claude/rules/python-packaging.md`.

## Reliability And Testing

- Do not guess the cause of a bug. Inspect the relevant code path, runtime evidence, tests, and logs before deciding what is broken.
- When debugging, prove the suspected cause from source of truth such as logs, failing tests, traces, reproducible behavior, or the actual implementation path.
- Fix bugs at the origin point where the incorrect behavior is introduced, not at a downstream layer that only hides the symptom.
- Do not patch around a bug by excluding, suppressing, or bypassing the failing path unless the user explicitly wants a temporary containment workaround.
- Prefer removing the condition that creates the bug over adding defensive coverage that lets the bug remain in the system.
- Fail loudly on invalid input; do not silently ignore bad data unless the existing flow explicitly requires it.
- Handle error paths deliberately; do not swallow exceptions.
- Return consistent error shapes and messages within the same subsystem.
- Do not add fallback behavior during a feature implementation or refactor unless the user explicitly requests compatibility fallback or the existing contract requires it.
- Avoid compatibility layers that mask defects, split behavior paths, or make debugging harder unless they are intentionally part of the design.
- Preserve existing auth, tenancy, permission, and workflow guarantees unless the task explicitly changes them.
- Prefer explicit guards and validation at boundaries: API input, event payloads, scheduler jobs, and external service responses.
- Add logs for operationally important failures, but do not log secrets or noisy duplicate details.
- Avoid best-effort writes or partial state updates unless they are intentional and documented.
- For retries, idempotency, and background jobs, preserve existing semantics unless the change explicitly modifies them.
- Do not hide bugs with silent fallbacks or defensive branching unless the user explicitly asks for that behavior.
- Add or update tests for behavior changes, not just happy paths.
- Test the smallest meaningful unit first, then broader integration points if needed.
- Cover edge cases, validation failures, and contract-sensitive behavior.
- Always think through edge cases before finalizing a plan or implementation.
- Do not remove tests to make a change pass unless the behavior is intentionally removed.
- Keep mocks aligned with real contracts; do not over-mock away the behavior being changed.
- When fixing a bug, prefer adding a regression test that fails before the fix.
- Update the relevant docs for the work when commands, behavior, contracts, workflows, or ownership expectations change.
- Do not silently hide contract problems from the backend; surface them in the correct layer.
- Preserve accessibility attributes, keyboard behavior, and existing interaction patterns.

---

## Python Conventions

### File And Module Layout

- Use `src/<package_name>/` layout. The installable package lives under `src/`, never at the repo root.
- Package and module names are `snake_case`, short, and singular (e.g., `core`, `adapter`, not `Cores` or `adapters_pkg`).
- One responsibility per module. If a module grows past ~300 lines or mixes concerns, split it along the existing folder boundary, not into a new `utils` bucket.
- Each subpackage owns an `__init__.py` that re-exports only the public surface other layers should depend on. Internal helpers stay private (underscore-prefixed) and are not re-exported.
- Tests mirror the source tree under `tests/` (e.g., `src/notesmcp/core/services.py` ↔ `tests/core/test_services.py`).
- File names are `snake_case.py`. Test files start with `test_`. Type-only stubs use `.pyi`.
- Co-locate fixtures with their test area in a local `conftest.py`. Cross-cutting fixtures go in the top-level `tests/conftest.py`.

### Naming

- `snake_case` for functions, methods, variables, modules, packages.
- `PascalCase` for classes, dataclasses, Protocols, Enums, exception types.
- `SCREAMING_SNAKE_CASE` for true module-level constants only.
- Underscore prefix (`_name`) marks module-private symbols. Two underscores only when name-mangling is actually needed (rare).
- Function names are verbs (`create_item`, `find_by_tag`). Predicates start with `is_` / `has_` and return `bool`.
- Avoid Hungarian prefixes and type-suffixes (`item_obj`, `tag_list`). The type system carries that information.

### Typing

- Type hints are required on every public function, method, and dataclass field. Inferred locals are fine.
- Use modern built-in generics (`list[str]`, `dict[str, int]`, `X | None`) — not `typing.List`, `typing.Dict`, `Optional[X]`.
- Use `typing.Protocol` (structural) for ports and adapter interfaces. Use ABCs only when you specifically need runtime `isinstance` checks or shared concrete behavior.
- Run `mypy --strict` (or `pyright` in strict mode) in CI. New code must type-check clean; do not paper over with blanket `# type: ignore` — narrow the ignore to the specific error code.
- Prefer `@dataclass(slots=True, frozen=True)` for value objects. Use `pydantic.BaseModel` only at I/O boundaries (HTTP requests, config loading, external API payloads).

### OOP Usage

- Default to functions and dataclasses. Reach for a class only when there is shared mutable state or a meaningful interface.
- Composition over inheritance. Inheritance is reserved for genuine "is-a" relationships and Protocol implementations.
- Keep classes small and single-purpose. A class with one public method should usually be a function.
- Constructors do no I/O. Build heavy resources in classmethod factories (`@classmethod def open(cls, path) -> "Adapter"`) so tests can construct cheap instances.
- Public methods on a service are the use-cases of that service; they take and return domain objects, not transport/DB types.
- Dependency injection is constructor-based and explicit. No global singletons, no hidden module-level state, no service locator.
- Do not use mutable default arguments. Default `None` and assign inside the body if needed.

### Exceptions

- Every error is rooted at `NotesMCPError` in `core/errors.py`. The main branches are `NotFoundError`, `ConflictError`, `ValidationError`, `AdapterError` and `ConfigError`, and there are many specific subclasses (`StaleWriteError`, `PreconditionFailedError`, `RecordValidationError`, `ReadOnlyError`, ...). Read the file and reuse one before adding a new type.
- Adapters translate their backend's native exceptions into one of these. The core never leaks `sqlite3.IntegrityError`, `httpx.HTTPStatusError`, etc., upward.
- Never use bare `except:` or `except Exception:` to suppress errors silently. If you catch, you log at the appropriate level and either re-raise, translate, or document explicitly why the error is recoverable.
- Use `raise ... from e` to preserve cause chains.
- Validation errors at boundaries return structured info (which field, why) — they are part of the API contract, not surprises.
- Do not use exceptions for control flow in hot paths.

### Logging And Observability

- Use the stdlib `logging` module via `logger = logging.getLogger(__name__)` at the top of each module. Never use `print` for runtime output (CLI user-facing output is the only exception).
- Configure logging once, in the process entry point (`entrypoint.py`, `web/app.py`). Libraries (core, adapters) only emit; they do not configure handlers.
- Log structured key/value context via `extra={...}` or a structured formatter (e.g., `structlog`). Free-text log lines are fine for humans but include identifiers (`item_id`, `project_id`, `request_id`).
- Levels:
  - `DEBUG` — verbose internal state, off by default.
  - `INFO` — significant lifecycle events (server start, adapter opened, migration applied).
  - `WARNING` — recoverable anomalies (retry, slow query, deprecated input).
  - `ERROR` — operation failed; user/caller will see a failure.
  - `CRITICAL` — process cannot continue.
- Never log secrets (API tokens, connection strings, passwords, full request bodies that may contain user data). Redact at the boundary; do not rely on log filters as the only defense.
- Every external call (HTTP, DB, MCP tool dispatch) is logged with duration and outcome at `INFO` or `DEBUG`.
- Errors are logged with `logger.exception(...)` at the point they are first handled, not at every layer they pass through.
- Request/operation correlation: generate a short ID at the entry point (MCP tool call, HTTP request) and propagate it through `extra={"request_id": ...}` so logs from a single operation can be stitched together.

### Concurrency

- Async by default in MCP server and FastAPI layers. Core services stay sync unless a real async dependency forces otherwise — don't make functions `async` just for symmetry.
- Never call `time.sleep` in async code. Use `asyncio.sleep`.
- For SQLite, use `aiosqlite` only if the adapter is async; otherwise run sync calls in a threadpool via `asyncio.to_thread`. Pick one pattern per adapter and stick with it.
- No shared mutable global state. If state must be shared, it lives behind an explicit service object passed in.

### Imports And Tooling

- Imports ordered: stdlib, third-party, first-party, local. One import per line for `from X import a, b` is fine; avoid wildcard imports.
- Absolute imports within the package (`from notesmcp.core import ...`), not relative imports across subpackages. Relative imports allowed only within the same subpackage.
- Format with `ruff format`. Lint with `ruff check` (rules: `E`, `F`, `I`, `B`, `UP`, `SIM`, `RUF`).
- Pinning: `pyproject.toml` declares ranges; the lock file (`uv.lock` or `poetry.lock`) is committed.
- Minimum Python: 3.11+ (we use `Self`, `tomllib`, `ExceptionGroup`, modern generics).

### Docstrings

- Public functions, classes, and modules carry a one-line docstring. Add a longer body only when behavior, invariants, or units are non-obvious.
- Docstring style: short summary line, blank line, optional details. No type info in docstrings — types are in the signature.
- Do not document obvious behavior. `def get_item(item_id: ItemId) -> Item:` does not need a docstring saying "gets an item by id."

### Testing

- `pytest` is the test runner. Test files: `test_*.py`. Test functions: `test_*`. One behavior per test.
- Use parametrize for input variations; do not write loops inside tests.
- Fixtures, not setup methods. Scope fixtures as narrowly as possible (`function` default).
- Service and aggregator tests run on a real `UnifiedCache` (`:memory:` or a SQLite file in `tmp_path`); there is no fake storage adapter. Source tests in `tests/sources/` fake the provider at the HTTP layer; `tests/sources/<name>/` covers each provider's HTTP client or stores.
- Don't mock what you own. Mock external services at the HTTP layer (e.g., `respx`, `httpretty`), not at our own service interfaces.
- Each bug fix gets a regression test that fails on the pre-fix code.
- Coverage is a signal, not a target. Aim for behavior coverage; do not write tests just to lift a percentage.

### Configuration And Secrets

- All config flows through one `Settings` object (pydantic-settings), loaded once at startup.
- Secrets come from environment variables or a local `.env` file (never committed). Never check secrets into git; never log them.
- Sources are chosen by `NOTESMCP_SOURCES` (see Architecture). Each source's credentials are validated only when that source is enabled.
- Fail fast at startup if required config for an enabled source is missing — do not lazy-fail on first use.
