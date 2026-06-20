# Changelog

All notable changes to NotesMCP are recorded here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); the project follows SemVer.

## [Unreleased]

### Added
- Push notifications for assigned-to-me deltas via per-source webhooks plus a server-sent-events stream that the dashboard subscribes to. GitHub is wired end-to-end as the reference implementation; Notion / Azure / Todoist ship stub `handle_webhook` methods raising `NotImplementedError` with a documented add-here pattern. New surface:
  - `POST /webhooks/{source}` — receiver. HMAC-SHA256 signature verified against a per-source `webhook_secret` credential (optional; missing secret logs a warning and accepts). On success, schedules a fire-and-forget `sync_source` and publishes a `source_webhook` event.
  - `GET /api/events` — text/event-stream broadcast with a 30 s heartbeat. Each subscriber gets a bounded queue; slow consumers drop events with a logged warning instead of stalling the publisher.
  - `SourceProvider.handle_webhook(headers, body, secret) -> WebhookResult` Protocol method.
  - GitHub `webhook_secret` credential field (optional, env: `NOTESMCP_GITHUB_WEBHOOK_SECRET`). Configure the matching value in GitHub's webhook UI.
  - `AggregatorService` event bus (`publish_event` / `subscribe_events`) and an `assigned_delta` event emitted automatically after a successful sync when new assigned-to-me items appear.
  - Dashboard JS pulses the affected source tile on each event — no auto-reload.
- Remote write-through for `mark_done`, `mark_undone`, `set_body`, and `set_due` on items hosted by GitHub, Notion, Azure DevOps, and Todoist. The aggregator now routes those operations through the source provider's API and only updates the local cache once the remote confirms. Unsupported (operation, provider) pairs continue to raise `ReadOnlyError`; `archive_item`, `update_item`, `set_project`, tag, dependency, and link operations stay local-only. Support matrix: `mark_done` (all four), `mark_undone` (GitHub, Notion, Todoist), `set_body` (GitHub, Notion), `set_due` (Notion, Azure, Todoist).
- `SourceProvider` Protocol grew optional `mark_done` / `mark_undone` / `set_body` / `set_due` methods. The `UnconfiguredSource` stub raises `NotConfiguredError` from each; concrete providers raise `NotImplementedError` for operations outside the matrix and the aggregator translates that to `ReadOnlyError`.
- MCP and web error handlers now surface `NotConfiguredError` as `{code: 'source_not_configured', status: 400}` so callers get a distinct code from `read_only` when a write targets a still-unconfigured source.
- Background sync ticker (`aggregator/background_sync.py`) that periodically syncs configured remote sources whose cached data has aged past their `<source>_stale_secs` budget. Activated by `AggregatorService.start_background_sync()` in both the web server and MCP stdio entry points. Interval configurable via `NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS` (default 30 s).
- `aggregator.errors.RateLimitFloorReached` — raised by `AggregatorService.sync_source` when the source's `ratelimit_remaining` is below its configured `<source>_ratelimit_floor`. Background sync logs it at INFO; manual callers see it as an exception.
- `notesmcp.security.errors.Forbidden(reason=...)` and `SessionExpired(next_path=...)` carry structured detail; the gating middleware and web error handlers share the same response builders so routes that raise these exceptions get identical output to middleware-triggered gates.
- `/settings` UI for configuring source credentials per provider, with encrypted SQLite storage (Fernet + PBKDF2-SHA256 480k derived from `NOTESMCP_MASTER_KEY`). Environment variables still override stored values.
- `/settings/security` UI for managing allowed origins and allowed IP/CIDR ranges, plus optional master-key gate on the whole dashboard and a `trust_proxy_headers` toggle.
- Schema-driven credential renderer: each source declares a `CREDENTIAL_SCHEMA` and a `from_credentials` classmethod; the UI iterates schemas generically with no per-source HTML.
- `AggregatorService.rebuild_source(name)` — hot-reload a single source under its existing per-source `asyncio.Lock` so in-flight syncs drain before the swap. No app restart needed after a credential save.
- `credentials/trial.trial_health_check(name, creds, *, cache)` — runs the provider's existing `SourceProvider.health_check()` against a transient instance built from submitted creds, used by the `/settings/{source}` POST handler to validate before persisting.
- `NOTESMCP_DISABLE_GATING=1` escape hatch — bypasses the request-gating middleware entirely if an operator locks themselves out via misconfigured allowlists. Every request logs a warning when active.
- Blob source split into three registry names — `dropbox`, `s3`, `gdrive` — each with its own `CredentialSchema` and `from_credentials_*` classmethod. Legacy `NOTESMCP_SOURCES=blob` is auto-rewritten by bootstrap (with a logged warning) based on `NOTESMCP_STORAGE_BACKEND`.

### Changed
- `notesmcp.core.models.LinkType` is now a `StrEnum` (was `Literal[...]`). String equality and `in` membership behave identically (e.g. `link_type == "related_to"` still works). The legacy `LINK_TYPES: frozenset[str]` constant is preserved as a compatibility shim so existing callers doing `link_type in LINK_TYPES` continue to compile and run. The enum members (`LinkType.RELATED_TO` etc.) expose the same string values as before.
- The gating middleware (`security/middleware.py`) refactored to raise `Forbidden` / `SessionExpired` via a shared `_check()` helper, with response shaping in `forbidden_response` / `session_expired_response`. Behaviour-preserving — same status codes, same redirect target.
- `aggregator.build_sources()` now requires a `credential_store` kwarg (a `CredentialStore` instance).
- `AggregatorService.__init__` gains a required `credential_store` kwarg, stored as `self._credential_store` and used by `rebuild_source`.
- Every `SourceProvider` declares a `CREDENTIAL_SCHEMA` class attribute; the registry resolves field values via env-then-store before constructing the source.
- `web/app.py` is now an assembly file: all route handlers live in `src/notesmcp/web/routes/main.py` (extracted in the same release) and `src/notesmcp/web/routes/settings.py` (new).

### Fixed
- Post-roadmap audit fixes (eight bugs from `docs/bug-review-verified.md`):
  - **GitHub multi-repo collision (HIGH).** Issue `external_id` is now `f"{owner}/{repo}#{number}"` so two repos sharing an issue number can't collide on the `UNIQUE(source, external_id)` cache constraint. Migration `0006_github_recache.sql` drops cached github items so the next sync repopulates with composite keys.
  - **Webhook secret enforcement (HIGH).** `POST /webhooks/{source}` returns `503 webhook_secret_required` when the provider declares a `webhook_secret` field but it's unset or empty. Closes the unauthenticated-flood path that existed when GitHub was configured without a secret.
  - **Webhook body-size cap (HIGH).** Set `app.config["MAX_CONTENT_LENGTH"] = WEBHOOK_MAX_BODY_BYTES` so Veloce rejects oversize bodies during dispatch instead of after the handler had already buffered the payload.
  - **Bulk silent truncation (HIGH).** `_run_bulk` overrides the caller's `ItemQuery.limit` to `MAX_BULK_LIMIT + 1` so the existing guard fires. Previously the default `limit=100` silently truncated matches and reported partial work as success.
  - **`kick_stale_syncs` throttle ordering (MEDIUM).** Throttle timestamp now advances only after a sync is actually scheduled. Fresh sources and `sync_status` failures no longer create 10 s blackouts. Concurrency safety preserved via a `_kick_pending` sentinel.
  - **`rebuild_source` httpx leak (MEDIUM).** `NotionSource`, `AzureSource`, and `TodoistSource` now expose `async def close()` so `_safe_close` releases the underlying httpx pool on swap.
  - **Notion property name discovery (MEDIUM).** `_ensure_open` discovers the first `rich_text` / `checkbox` / `date` property of the database schema; writes target those names with the legacy `"Body"` / `"Done"` / `"Due"` literals retained as fallback for existing-schema users.
  - **SSE dead `is_disconnected` check + subscriber cap (MEDIUM).** Removed the always-`False` `is_disconnected` poll — Veloce cancels the generator on disconnect. Added `MAX_SSE_SUBSCRIBERS = 200` so `subscribe_events` refuses new subscribers beyond the cap.
- Remote write-through now serializes against background sync on the same source by acquiring `self._locks[source]` around the `_remote_write` + `_write_cache_row` pair in `mark_done` / `mark_undone` / `set_body` / `set_due`, so an in-flight sync cannot clobber a freshly-written cache row with stale upstream data.
- `AggregatorService._remote_write` now raises `AdapterError` (not `ReadOnlyError`) when a remote cache row is missing `external_id`, matching the existing `external_url`-missing path; both are cache-corruption symptoms and now surface with the same category.
- Notion `set_body` translates the Notion-side 400 validation error into a clearer `AdapterError` that hints "database may be missing a 'Body' property" when the response code is `validation_error`, instead of a generic `notion page update failed: 400`.
- Todoist `set_due(due_at=None)` clears the due date via the documented null-clear payload (`{"due_date": null, "due_datetime": null, "due_string": null}`) rather than the natural-language `{"due_string": "no date"}` parse, so it's robust against Todoist's NLP changing.

### Removed
- `Settings.sources_list` property — superseded by `bootstrap._resolve_source_names`, which handles legacy backend mapping and is the single source of truth for the active source list.
- GitHub item cache is rebuilt on first sync after upgrading. Bug fix for multi-repo issue-number collisions required re-keying by `{owner}/{repo}#{number}`. Local-only state on cached github items (snooze, archive, body edits made through the dashboard) will be reset to provider-canonical values on the next sync.

### Security
- `/settings/*` is gated by a signed-cookie session (`notesmcp_session`) tied to `NOTESMCP_MASTER_KEY` via HMAC-SHA256. Sessions invalidate on server restart with a different master key (the HMAC key derives from the env var directly, so a key change invalidates every existing cookie).
- Default behavior is permissive — empty allowlists / disabled master-key gate let everything through, matching pre-release behavior. The dashboard only enforces restrictions an operator explicitly saves via `/settings/security`.
- The Azure attachment proxy at `/api/sources/azure/attachment/{guid}` no longer labels SVG payloads as `image/svg+xml`. Same-origin SVG with inline `<script>` is an XSS vector for any user who can write to an Azure work item description; unrecognised payloads now fall back to `application/octet-stream`. The response additionally carries `Content-Security-Policy: default-src 'none'; sandbox` and `X-Content-Type-Options: nosniff` as defense-in-depth.
- The Azure attachment URL rewriter in `sources/azure.py` now strips all query string parameters except an explicit allowlist (`fileName`, `download`). Previously a malicious description embedding extra params would round-trip them through the proxy URL, allowing reflection of attacker-controlled strings into the user's browser bar.
