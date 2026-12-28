# Deploying NotesMCP as one central server

One server, used over HTTPS from several devices by many Claude / agent sessions (MCP over HTTP)
plus the web UI. Single owner, not multi-tenant.

## What the production settings do

| Setting | Effect |
|---|---|
| `NOTESMCP_REQUIRE_AUTH=1` | Every `/api`, `/mcp` and `/metrics` call needs an API key, loopback included. |
| `NOTESMCP_ALLOWED_HOSTS=<name,...>` | Extra `Host` names a keyless loopback caller may use (a local reverse proxy that forwards the public name). Without a key, requests whose `Host` is not `localhost`, `127.0.0.1` or `::1` are refused with `browser_request_refused`, which stops a web page reaching the API through DNS rebinding. |
| `NOTESMCP_TRUSTED_PROXIES=<ip,...>` | Forwarded headers are believed only from these proxy addresses. Without it, any request carrying `X-Forwarded-For`, `Forwarded` or `X-Real-IP` is treated as remote. From these peers the server (uvicorn included) takes the browser's address and `X-Forwarded-Proto`, so the sign-in cookie gets `Secure`, `Strict-Transport-Security` is sent over https, and each visitor has their own rate-limit bucket and sign-in backoff. |
| `NOTESMCP_COOKIE_SECURE=auto\|on\|off` | `Secure` flag on the Settings sign-in cookie. `auto` (default) sets it when the browser used https, directly or through a trusted proxy; `on` forces it (use when TLS ends at a proxy you cannot declare); `off` only for plain-http testing. |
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
4. Keep one worker. SSE, agent wake-ups, rate limits and the sign-in backoff live in the process (webhook delivery ids are kept in the database for 7 days, so a restart still recognises a replay).

Using nginx instead? See `nginx.conf.example`: the read timeout must exceed 60 s (agent long-polls)
and `/api/v1/events` must not be buffered.

> **Checked automatically** by `deploy/smoke.sh`, which CI runs as the `docker-smoke` job (locally:
> `WITH_PROXY=1 WITH_NGINX=1 LONG_POLL=1 deploy/smoke.sh`). It builds the image and checks: refusal of a
> public bind until a key exists, probes open and `/api`, `/mcp`, `/metrics` closed, key scopes, the
> 19-tool `core` set, the healthcheck, a 2 s stop with an open stream, the compose stack behind
> **Caddy** and `nginx.conf.example` behind **nginx** (keyless and spoofed `X-Forwarded-For` requests get
> 401, unbuffered SSE), and a full 60 s `agent_recv` long-poll through each proxy (200, no 504).
> **Not verified:** real TLS issuance for a public domain (needs public DNS; the proxies were tested
> with a self-signed or local-CA certificate).

## Deploying on Render

`render.yaml` at the repository root is a Blueprint: one Docker web service (`deploy/Dockerfile.render`) with a
1 GB persistent disk at `/data`. A disk needs a paid plan; on a free instance the database is lost on every
restart.

1. In Render: **New > Blueprint**, pick this repository, and apply. Render generates `NOTESMCP_MASTER_KEY`.
2. First start: the disk has no API key, so `deploy/render-start.sh` creates one admin key and writes it to
   `/data/FIRST_ADMIN_KEY` (mode 600); the **Logs** show only the path, never the key. Open the service **Shell**,
   run `cat /data/FIRST_ADMIN_KEY`, copy it (the Bearer token for MCP and the phone app), then `rm /data/FIRST_ADMIN_KEY`.
   `NOTESMCP_FIRST_KEY_FILE` changes the path.
3. Open the service URL, sign in to **Settings** with the master key (Environment tab), then mint a key per
   device under Settings > Keys and revoke the first admin key if you like.
4. **Settings > Sign-in**: choose "Only people who are signed in".
5. **Settings > Connect**: add the providers you want (GitHub, Todoist, Notion, Dropbox); tokens are stored
   encrypted on the disk, not in the environment.

Render ends TLS at a proxy whose addresses are not published, so the Blueprint sets `NOTESMCP_COOKIE_SECURE=on`
and does not declare `NOTESMCP_TRUSTED_PROXIES`: the app cannot tell visitors apart behind it, so anonymous
visitors share one rate-limit bucket (a signed-in browser and each API key still get their own).

Backups: Render disks have snapshots; also copy the database off the machine with `notesmcp --backup` from a shell.

Render on Postgres instead of a disk (`NOTESMCP_DATABASE_URL`, e.g. the free plan with Supabase): without a disk
Render starts the new instance while the old one still runs and holds the database, and the new one would be
refused, so every deploy failed while the old one was awake. Set `NOTESMCP_DATABASE_HANDOFF_WAIT_S=90` on the
service. The old server then hands the database over: it lets writes already on their way to GitHub, Todoist or
another source finish and record (up to 30 s), then for the 10 to 30 s the new one takes to start, saves answer
"try again in a moment" (503 with Retry-After) while reads keep working. The old one never takes the database
back: what it holds in memory may be older than what the new one saved meanwhile. If the new one goes away without
the database, the old one exits with an error and Render starts the service again with the current state (a short
restart, only when a deploy fails during the switch). Keep at least one API key: a database whose last key was revoked while the server
ran makes the next start mint a placeholder first, which the running server refuses, so create a key in Settings
on the running server before deploying. The first deploy after adding the setting still meets an old server without it:
deploy that one while the instance sleeps (about 15 minutes without requests), or it fails as before.
Without a disk, attachment files stay on the instance (`NOTESMCP_ATTACHMENTS_PATH`) while their records are in
Postgres, so an upload is lost on the next deploy or restart; such a deployment does not keep attachments.
`deploy/render-start.sh` checks Postgres for an API key before the first start, so a restart mints nothing; it recognises Postgres only from `NOTESMCP_DATABASE_URL` in the service environment written as `postgresql://` or `postgres://` (not from `.env` or `config.toml`), so set it there in that form.

## Connecting clients

Use the HTTP MCP endpoint, not stdio, so every device shares one database.

- **Claude Code:** `claude mcp add --transport http notesmcp https://notes.example.com/mcp --header "Authorization: Bearer nmcp_<prefix>.<secret>"`
- **Claude Code or claude.ai, without a key:** give it only `https://notes.example.com/mcp`, sign in to
  NotesMCP in the browser and press Allow (`claude mcp add --transport http notesmcp
  https://notes.example.com/mcp`, then `/mcp` and Authenticate). It needs `NOTESMCP_PUBLIC_URL` set to
  the `https` address. claude.ai connects from its own servers, so it cannot reach an address that
  only your network or tailnet can open; Claude Code on a device inside it can.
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
