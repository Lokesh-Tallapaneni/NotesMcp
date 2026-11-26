# F-21 — Runtime, diagnostics and deployment

**Status:** Implemented; single-process deployment constraints apply.  
**Evidence:** `entrypoint.py`, `bootstrap.py`, `startup.py`, `doctor.py`, `config.py`, `deploy/`, `ecosystem.config.cjs`; tests `tests/test_doctor.py`, `tests/production/`.

## 1. Problem and context
A personal information system must start predictably, protect its data and make operational failures diagnosable. Users may run it locally or deploy it to a small server. Incorrect multi-worker deployment can silently break in-memory coordination.

## 2. Goals and non-goals
**Goals:** Provide one CLI with stdio, web and doctor modes; deterministic configuration; migrations; health checks; safe diagnostics; documented deployment and backup/restore.

**Non-goals:** Kubernetes orchestration, high-availability clustering or multi-tenant production operations in the current release.

## 3. Current behaviour
The CLI supports stdio MCP, `--web`, `--doctor`, password reset and key minting. Settings resolve from defaults, config file, .env and environment variables. The active server uses SQLite and is designed for one worker. The doctor command runs migrations and a rolled-back write probe. Deployment examples cover Linux service and reverse proxy. SQLite WAL-safe backup is documented.

## 4. Requirements and acceptance criteria
- **OPS-01:** Invalid configuration fails at startup with a clear, secret-redacted message.
- **OPS-02:** Doctor reports resolved non-secret settings, migration health and write capability without leaving probe data.
- **OPS-03:** Web startup binds only to configured host/port and refuses unsafe public access without authentication.
- **OPS-04:** Deployment documentation states the single-worker constraint and why it exists.
- **OPS-05:** Backup and restore instructions account for SQLite WAL consistency.
- **OPS-06:** Graceful shutdown closes background tasks and storage resources.
- **OPS-07:** Logs support text/JSON format and redact credentials.

## 5. Edge cases and quality
Handle corrupt DBs, failed migrations, interrupted shutdown, reverse-proxy headers, port bind failure, clock/timezone configuration errors and missing master key. Do not recommend copying a live SQLite DB file without WAL-safe backup.

## 6. Alternatives and trade-offs
SQLite and one process reduce operational burden for personal use. Multi-worker support would require externalized rate limits, SSE fanout, wake registry and other shared state. Postgres is documented as a scale path, not the active server storage backend in this baseline.

## 7. Assumptions and open questions
- Define migration and backup retention policy.
- Establish criteria for introducing Postgres as active storage.
- Add a shared event/wake/rate-limit layer before multi-worker deployment.
- Decide whether remote worker execution changes the deployment threat model.

## 8. Revision history
- 2026-11-26 — Initial specification.
