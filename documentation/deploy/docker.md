# Docker

This page sets up NotesMCP with Docker Compose on a Linux server, behind Caddy, which gets and renews an HTTPS certificate for your domain. Use it for a VPS or a home server that has a public domain name pointing at it.

You need:

- a Linux server with Docker and the Compose plugin,
- a domain name (for example `notes.example.com`) whose DNS points at the server,
- ports 80 and 443 open to the internet (Caddy needs both to get the certificate),
- a copy of the NotesMCP repository on the server (the image is built from it; no prebuilt image is published).

## What is in the repository

| File | What it is |
|---|---|
| `deploy/Dockerfile` | The server image: Python 3.12, NotesMCP with the Postgres driver included, `notesmcp --web` as the command. |
| `deploy/compose.yaml` | Two services on a private network: `notesmcp` and `caddy`. |
| `deploy/Caddyfile` | Caddy's site: HTTPS for `{$DOMAIN}`, proxied to `notesmcp:8765` without buffering. |

The image sets these defaults:

| Setting | Value in the image | Meaning |
|---|---|---|
| `NOTESMCP_WEB_HOST` | `0.0.0.0` | Listen on every interface inside the container. |
| `NOTESMCP_SQLITE_PATH` | `/data/notes.db` | The database file, on the `/data` volume. |
| `NOTESMCP_REQUIRE_AUTH` | `1` | Every `/api`, `/mcp` and `/metrics` call needs an API key, even from inside the container (a browser signed in to the web dashboard may still use `/api`). |
| Port | `8765` | The port the server listens on. |
| Volume | `/data` | The database, attachments (`/data/attachments`) and agent working folders (`/data/agents`). |

The compose file adds `NOTESMCP_TRUSTED_PROXIES: 172.30.0.2`, the fixed address it gives Caddy, so the server believes the visitor address and `https` that Caddy forwards, and nobody else's.

## Set it up

1. Get the code onto the server and go to the `deploy` folder:

    ```bash
    git clone YOUR_REPOSITORY_URL notesmcp
    cd notesmcp/deploy
    ```

2. Create a master key. Any long random string works; for example:

    ```bash
    python3 -c "import secrets; print(secrets.token_urlsafe(32))"
    ```

3. Create the file `deploy/.env` (Compose reads it for both the `${DOMAIN}` variable and the `notesmcp` service's environment):

    ```ini title="deploy/.env"
    DOMAIN=notes.example.com
    NOTESMCP_MASTER_KEY=PASTE_THE_KEY_FROM_STEP_2
    # The zone that decides "today" and "overdue" (default: the container's zone, usually UTC)
    NOTESMCP_TIMEZONE=Europe/Berlin
    # Optional: publish the smaller everyday MCP tool set instead of the full catalogue
    NOTESMCP_MCP_TOOLSET=core
    ```

    !!! danger "Set `NOTESMCP_MASTER_KEY`"
        Without it, NotesMCP generates a key and writes it to its config folder, which inside the container is not on the `/data` volume. Recreating the container would then lose the key, and with it every source credential you saved. Keep a copy of the key outside the server too, for example in a password manager.

    Keep `.env` private: `chmod 600 .env`. Do not commit it.

4. Mint the first API key. The server refuses to listen on a public address until at least one key exists:

    ```bash
    docker compose run --rm notesmcp notesmcp --mint-key my-laptop --scope write --expires-days 180
    ```

    The key (it starts with `nmcp_`) is printed once. Copy it now. Without `--kind person` the key is an agent key, whose changes are listed in Review; see [API keys](../ai/api-keys.md) for scopes and kinds.

5. Start both services:

    ```bash
    docker compose up -d
    ```

    Caddy asks for a certificate for `DOMAIN` on its first start. Watch it with `docker compose logs -f caddy`.

6. Open `https://notes.example.com/settings`. Before a password exists you sign in with the master key. Then, under Settings › Sign-in, set a password (at least 10 characters) and, if you like, turn on sign-in codes. See [Security checklist](security.md).

7. Connect your devices and AI tools with one key each, minted under Settings › API keys (**New key**). See [Connect an AI client](../getting-started/connect-ai.md) and [The phone app](../getting-started/phone.md).

!!! note "The first-run setup page does not open remotely"
    The `/setup` page, where a desktop install chooses its password, works only on the computer that runs NotesMCP and only with the one-time address printed at startup. On a server you sign in with the master key instead, as in step 6.

## Environment

Put any setting in `deploy/.env` as `NOTESMCP_<NAME>=value`; the full list is in [Settings reference](../reference/settings.md). Settings commonly used on a server:

| Setting | Default | Use |
|---|---|---|
| `NOTESMCP_MASTER_KEY` | none (a generated `master.key`) | Required in Docker; see above. |
| `NOTESMCP_TIMEZONE` | this computer's zone, else UTC | The calendar day for Today, overdue and due dates. |
| `NOTESMCP_SOURCES` | every registered source | Which sources are offered, as a comma list such as `local,github,todoist`. |
| `NOTESMCP_MCP_TOOLSET` | `full` | `core` publishes the everyday tools, `search` three discovery tools. |
| `NOTESMCP_MCP_CORE_MESSAGING` | `false` | With `core`, also publish the tools agents message each other with. |
| `NOTESMCP_DATABASE_URL` | the SQLite file | `postgresql://...` to keep the data in Postgres; see [Database](database.md). |
| `NOTESMCP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |
| `NOTESMCP_LOG_FORMAT` | `text` | `json` for a log collector. |
| `NOTESMCP_COOKIE_SECURE` | `auto` | `auto` marks the sign-in cookie `Secure` when the browser used https (here: through Caddy). |

!!! warning "Switches that widen trust are read from the environment only"
    `NOTESMCP_TRUSTED_PROXIES`, `NOTESMCP_TRUST_PROXY_HEADERS`, `NOTESMCP_ALLOWED_HOSTS`, `NOTESMCP_ALLOW_UNAUTHENTICATED_API` and `NOTESMCP_DISABLE_GATING` stop startup if NotesMCP finds them in its own `.env` file or `config.toml`. Docker's `env_file` and `environment:` put variables into the process environment, so setting them through Compose works.

## Health checks and probes

| Path | Key needed | Answer |
|---|---|---|
| `/healthz` | no | Liveness: `{"status": "ok", ...}` with the server version and a random instance id. |
| `/readyz` | no | Readiness: `200` with `"status": "ready"` (or `"degraded"` when a source is stale or failing) and per-state source counts; `503` with `"database": "unavailable"` when the database does not answer. |
| `/metrics` | yes | Prometheus metrics. |

The image's `HEALTHCHECK` calls `/readyz` every 30 seconds (5 second timeout, 20 second start period), so `docker ps` shows the container unhealthy while the database is unreachable. Neither probe reveals item or source names.

## Everyday commands

Run these from the `deploy` folder.

```bash
docker compose logs -f notesmcp                         # follow the server log
docker compose exec notesmcp notesmcp --doctor          # check settings, database and sources
docker compose exec notesmcp notesmcp --mint-key phone --scope write --kind person
docker compose up -d                                    # after changing .env (recreates the container)
```

`--doctor` prints the resolved settings with secrets redacted, runs migrations, checks that the database takes a write, and makes a live call to each source that has credentials. On SQLite it can run while the server runs.

On Postgres the running server holds the database, so both `exec` commands above are refused. Create the key under Settings › API keys instead, or stop the server and run the command in a one-off container:

```bash
docker compose stop notesmcp
docker compose run --rm notesmcp notesmcp --doctor
docker compose up -d
```

For backups, see [Backups and upgrades](backups-upgrades.md#docker). For upgrading, see [Upgrading with Docker](backups-upgrades.md#upgrading-with-docker).

## Using Postgres

The image already contains the Postgres driver. Add the URL to `deploy/.env` and restart:

```ini title="deploy/.env"
NOTESMCP_DATABASE_URL=postgresql://notesmcp:YOUR_PASSWORD@db.example.com:5432/notesmcp?sslmode=require
```

Attachments are files, so they stay on the `/data` volume even when the database is in Postgres: keep the volume. To move existing data, see [Moving between SQLite and Postgres](database.md#moving-between-sqlite-and-postgres).

## Keep it to one container

Do not scale the `notesmcp` service or run a second container on the same volume or database: live updates, agent wake-ups, rate limits and the sign-in backoff are held in the process. See [One process, by design](index.md#one-process-by-design).

## Using nginx instead of Caddy

`deploy/nginx.conf.example` is a working nginx site for NotesMCP on the same machine. Its two requirements apply to any proxy: a read timeout longer than 60 seconds (agents long-poll for up to 60 seconds) and no buffering on `/api/v1/events`. See [Behind your own reverse proxy](network.md#behind-your-own-reverse-proxy).
