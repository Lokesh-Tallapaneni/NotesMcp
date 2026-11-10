# Deploying NotesMCP as one central server

One server, used over HTTPS from several devices by many Claude / agent sessions (MCP over HTTP)
plus the web UI. Single owner, not multi-tenant.

## What the production settings do

| Setting | Effect |
|---|---|
| `NOTESMCP_REQUIRE_AUTH=1` | Every `/api`, `/mcp` and `/metrics` call needs an API key, loopback included. |
| `NOTESMCP_TRUSTED_PROXIES=<ip,...>` | Forwarded headers are believed only from these proxy addresses. Without it, any request carrying `X-Forwarded-For`, `Forwarded` or `X-Real-IP` is treated as remote. |
| `NOTESMCP_WEB_HOST=0.0.0.0` | Listen on all interfaces. The server **refuses to start** on a non-loopback address until an API key exists. |
| `NOTESMCP_MCP_TOOLSET=core` | Publish the ~20 everyday MCP tools instead of the full catalogue (`search` publishes three discovery tools). Cuts the context each agent session spends on tool schemas. |
| `NOTESMCP_STDIO_BACKGROUND_SYNC=0` | For stdio sessions on a machine that also uses the central server: no duplicate sync loop. |

## Steps (Docker + Caddy)

1. `cp .env.example .env` and set `DOMAIN` and `NOTESMCP_MASTER_KEY`.
2. Mint a key per device or agent (the secret is printed once); give each the least scope it needs:
   `docker compose run --rm notesmcp notesmcp --mint-key claude-laptop --scope write --expires-days 180`
   (`read` for dashboards and read-only agents, `admin` only where sync or source management is needed).
3. `docker compose up -d`. Probes: `GET /healthz` (liveness) and `GET /readyz` (database ok, source
   counts; 503 when the database is down). `GET /metrics` (Prometheus) needs a key.
4. Keep one worker. Webhook replay protection, SSE and agent wake-ups live in the process.

Using nginx instead? See `nginx.conf.example`: the read timeout must exceed 60 s (agent long-polls)
and `/api/events` must not be buffered.

> **Checked automatically** by `deploy/smoke.sh`, which CI runs as the `docker-smoke` job (and which
> you can run locally with `WITH_PROXY=1 deploy/smoke.sh`). Originally verified by hand (Docker 29 on
> Windows, `DOMAIN=localhost`): the image builds; the server refuses
> a public bind until a key exists and exits cleanly; `/healthz` and `/readyz` answer without a key
> while `/api`, `/mcp` and `/metrics` return 401; a `write` key can create items but gets 403 on sync;
> through Caddy a request with no key (even with a spoofed `X-Forwarded-For: 127.0.0.1`) gets 401;
> the `core` toolset publishes 19 tools; SSE streams without buffering; stopping the container with
> an open stream takes about 2 s. **Not verified:** real TLS issuance for a public domain, the nginx
> example, and long-lived `agent_recv` polls through the proxy. The nginx file is not exercised by the script.

## Connecting clients

Use the HTTP MCP endpoint, not stdio, so every device shares one database.

- **Claude Code:** `claude mcp add --transport http notesmcp https://notes.example.com/mcp --header "Authorization: Bearer nmcp_<prefix>.<secret>"`
- **Claude Desktop and other clients:** point the remote-server setting at the same URL and send the
  same `Authorization: Bearer ...` header. Clients that only speak stdio can bridge with `mcp-remote`.
- Check your client's current documentation for the exact command; flags change between releases.

## Backups and restore

- Online copy at any time: `notesmcp --backup /backups/notes-DATE.db` (refuses to overwrite a file).
  Schedule it with cron or a systemd timer and ship the file off the machine.
- Before applying a schema upgrade the server copies the database next to itself as
  `notes.db.pre-migrate-v<N>-<timestamp>.bak` and keeps the newest three.
- **Restore drill** (do it once before relying on the server): stop the server, move `notes.db`
  (and `notes.db-wal`, `notes.db-shm`) aside, copy a backup to `notes.db`, start the server, open the
  dashboard and run `notesmcp --doctor`. It reports search-index coverage; `notesmcp --reindex`
  repairs it.
- Store the master key separately from backups. It unlocks the credential vault.
