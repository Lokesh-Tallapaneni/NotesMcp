# Changelog

All notable changes to NotesMCP are recorded here. Format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); the project follows SemVer.

## [Unreleased]

### Added
- `/settings` UI for configuring source credentials per provider, with encrypted SQLite storage (Fernet + PBKDF2-SHA256 480k derived from `NOTESMCP_MASTER_KEY`). Environment variables still override stored values.
- `/settings/security` UI for managing allowed origins and allowed IP/CIDR ranges, plus optional master-key gate on the whole dashboard and a `trust_proxy_headers` toggle.
- Schema-driven credential renderer: each source declares a `CREDENTIAL_SCHEMA` and a `from_credentials` classmethod; the UI iterates schemas generically with no per-source HTML.
- `AggregatorService.rebuild_source(name)` — hot-reload a single source under its existing per-source `asyncio.Lock` so in-flight syncs drain before the swap. No app restart needed after a credential save.
- `credentials/trial.trial_health_check(name, creds, *, cache)` — runs the provider's existing `SourceProvider.health_check()` against a transient instance built from submitted creds, used by the `/settings/{source}` POST handler to validate before persisting.
- `NOTESMCP_DISABLE_GATING=1` escape hatch — bypasses the request-gating middleware entirely if an operator locks themselves out via misconfigured allowlists. Every request logs a warning when active.
- Blob source split into three registry names — `dropbox`, `s3`, `gdrive` — each with its own `CredentialSchema` and `from_credentials_*` classmethod. Legacy `NOTESMCP_SOURCES=blob` is auto-rewritten by bootstrap (with a logged warning) based on `NOTESMCP_STORAGE_BACKEND`.

### Changed
- `aggregator.build_sources()` now requires a `credential_store` kwarg (a `CredentialStore` instance).
- `AggregatorService.__init__` gains a required `credential_store` kwarg, stored as `self._credential_store` and used by `rebuild_source`.
- Every `SourceProvider` declares a `CREDENTIAL_SCHEMA` class attribute; the registry resolves field values via env-then-store before constructing the source.
- `web/app.py` is now an assembly file: all route handlers live in `src/notesmcp/web/routes/main.py` (extracted in the same release) and `src/notesmcp/web/routes/settings.py` (new).

### Security
- `/settings/*` is gated by a signed-cookie session (`notesmcp_session`) tied to `NOTESMCP_MASTER_KEY` via HMAC-SHA256. Sessions invalidate on server restart with a different master key (the HMAC key derives from the env var directly, so a key change invalidates every existing cookie).
- Default behavior is permissive — empty allowlists / disabled master-key gate let everything through, matching pre-release behavior. The dashboard only enforces restrictions an operator explicitly saves via `/settings/security`.
