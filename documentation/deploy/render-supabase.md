# Render and Supabase

This page runs NotesMCP on [Render](https://render.com), a hosting platform that builds the Docker image from your repository and serves it over HTTPS. Choose one of two layouts:

| Layout | Data lives in | Render plan | Attachments | Page section |
|---|---|---|---|---|
| Persistent disk | A SQLite file on a Render disk at `/data` | Paid (a disk needs one) | Kept | [With a persistent disk](#with-a-persistent-disk) |
| Postgres | A Postgres 16+ database, for example on Supabase | Free works | Not kept | [With Postgres (Supabase)](#with-postgres-supabase) |

Both use `deploy/Dockerfile.render` and its start script `deploy/render-start.sh`, and both run exactly one instance: live updates, agent wake-ups, rate limits and the sign-in backoff are held in the process.

!!! warning "A free instance without Postgres loses its data"
    A free Render instance has no persistent disk. With the default SQLite file, every restart or deploy starts from an empty database. On the free plan, use the Postgres layout.

## With a persistent disk

The repository's `render.yaml` is a Blueprint for this layout: one Docker web service on the `starter` plan with a 1 GB disk mounted at `/data`, health check `/readyz`, one instance.

1. In your copy of the repository, review `render.yaml` before you apply it. Change at least:
    - `region` to the one nearest to you,
    - `NOTESMCP_TIMEZONE` to your zone (it decides Today, overdue and due dates),
    - `NOTESMCP_SOURCES` to the sources you want offered.

2. In Render, choose **New › Blueprint**, pick your repository, and apply. Render generates `NOTESMCP_MASTER_KEY`; you can read it in the service's **Environment** tab.

3. On the first start the disk has no API key, and the server refuses to listen publicly without one. `render-start.sh` therefore creates one admin key and writes it to `/data/FIRST_ADMIN_KEY` (readable only by the service user). The log shows the path, never the key. Open the service **Shell** and run:

    ```bash
    cat /data/FIRST_ADMIN_KEY
    rm /data/FIRST_ADMIN_KEY
    ```

    Copy the key before you delete the file. `NOTESMCP_FIRST_KEY_FILE` changes where it is written.

4. Open the service URL at `/settings` and sign in with the master key from the Environment tab. Under Settings › Sign-in, set a password; under Settings › API keys, create one key per device or AI tool (**New key**), and revoke the first admin key once you no longer need it.

5. Under Settings › Sources, connect the providers you want. Their tokens are stored encrypted in the database on the disk, not in Render's environment.

What the Blueprint sets:

| Variable | Value | Why |
|---|---|---|
| `NOTESMCP_WEB_PORT`, `PORT` | `10000` | The port Render routes to. |
| `NOTESMCP_WEB_HOST` | `0.0.0.0` | Listen beyond loopback. |
| `NOTESMCP_REQUIRE_AUTH` | `1` | Every API, MCP and metrics call needs a key. |
| `NOTESMCP_SQLITE_PATH` | `/data/notes.db` | The database, on the disk. |
| `NOTESMCP_ATTACHMENTS_PATH` | `/data/attachments` | Uploaded files, on the disk. |
| `NOTESMCP_CONFIG_DIR` | `/data/config` | `config.toml`, on the disk. |
| `NOTESMCP_COOKIE_SECURE` | `on` | Render ends TLS at its own proxy, so the app cannot see https itself; the sign-in cookie is marked `Secure` explicitly. |
| `NOTESMCP_MCP_TOOLSET` | `core` | Publishes the everyday MCP tools instead of the full catalogue. |
| `NOTESMCP_MASTER_KEY` | generated | Unlocks the saved source credentials and signs you in before a password exists. |

!!! danger "Do not change `NOTESMCP_MASTER_KEY` casually"
    The saved source credentials are encrypted with it. If you replace the value in the Environment tab, those credentials can no longer be read: sources show as not connected until you enter their credentials again. Keep a copy of the key outside Render.

!!! note "Visitors share one rate-limit bucket"
    Render's proxy addresses are not published, so the Blueprint does not set `NOTESMCP_TRUSTED_PROXIES` and the app cannot tell anonymous visitors apart. They share one rate-limit bucket; a signed-in browser and each API key still get their own.

**Backups:** Render disks have snapshots. Also copy the database off Render from the Shell with `notesmcp --backup /data/notes-backup.db` and download it; see [Backups and upgrades](backups-upgrades.md).

## With Postgres (Supabase)

Here the data lives in a Postgres database, so the Render service needs no disk and can run on the free plan. The steps use Supabase; any Postgres 16 or newer works.

### 1. Prepare the database

1. Create a Supabase project. NotesMCP needs Postgres 16 or newer and refuses to start on an older server.
2. Copy a connection string that keeps one session open:
    - the **direct connection** (port 5432), or
    - the **Session pooler** (port 5432, user `postgres.<project-ref>`) when the direct host is IPv6-only and your host cannot reach IPv6.

    Do not use the transaction pooler on port 6543. NotesMCP holds a lock for the lifetime of its session, which a transaction pooler would hand to another client; the server refuses a URL with port `6543` or a host containing `-pooler`.

3. NotesMCP keeps its tables in its own schema, `notesmcp`, which it creates on first start. Supabase serves the `public` schema over its Data API, so this keeps NotesMCP's tables out of reach of the project's API keys. If the database user may not create schemas, create it once in the SQL editor:

    ```sql
    CREATE SCHEMA notesmcp AUTHORIZATION postgres;
    ```

    Use the user from your connection string in place of `postgres`.

### 2. Create the Render service

Start from the Blueprint and change it for Postgres, in your copy of `render.yaml`:

1. Remove the `disk:` block and set `plan: free` (or keep a paid plan).
2. Add these variables under `envVars`:

    ```yaml
          - key: NOTESMCP_DATABASE_URL
            sync: false        # Render asks for the value; it is never committed
          - key: NOTESMCP_DATABASE_HANDOFF_WAIT_S
            value: "90"
    ```

3. In Render, choose **New › Blueprint** and apply it. Render asks for the value of `NOTESMCP_DATABASE_URL` while it creates the service; paste your connection string:

    ```text
    postgresql://postgres.YOUR_PROJECT_REF:YOUR_PASSWORD@YOUR_POOLER_HOST:5432/postgres?sslmode=require
    ```

    Keep it in the service environment and starting with `postgresql://` or `postgres://`: the start script recognises Postgres only from that variable in that form (not from a `.env` file or `config.toml`). Render asks only when the Blueprint is first created; to change the value later, edit it in the service's **Environment** tab.

### 3. First sign-in

There is no disk to hand a key over on, so on a database without any API key `render-start.sh` mints a read-only placeholder key named `render-bootstrap` and throws its secret away. Nobody can use it; it only lets the server start on a public address.

1. Open the service URL at `/settings` and sign in with `NOTESMCP_MASTER_KEY` from the Environment tab.
2. Under Settings › Sign-in, set a password.
3. Under Settings › API keys, create the keys you need, then revoke `render-bootstrap`.
4. Under Settings › Sources, connect your providers.

On later starts the script finds an active key in Postgres and mints nothing.

!!! warning "Attachments are not kept"
    Without a disk, uploaded files are written to the instance's own storage while their records go to Postgres. The files disappear on the next deploy or restart, so this layout does not keep attachments.

!!! warning "Keep at least one API key"
    If the last active key is revoked while the server runs, the next start mints a new placeholder first, which the running server then refuses during the handover. Before deploying, make sure at least one key exists (create one in Settings on the running server).

### Zero-downtime deploys on Postgres

Without a disk, Render starts the new instance while the old one still runs. The old one holds the database lock, so a new server would be refused and the deploy would fail. `NOTESMCP_DATABASE_HANDOFF_WAIT_S` (seconds, 0 to 600, default 0) turns that refusal into a handover. Both the old and the new server must have it set.

```mermaid
sequenceDiagram
    participant Old as Old server
    participant DB as Postgres
    participant New as New server
    New->>DB: Ask for the database (waits up to HANDOFF_WAIT_S)
    Old->>Old: Refuse new saves (503, Retry-After), reads keep working
    Old->>Old: Let provider writes already under way finish (up to 30 s)
    Old->>DB: Release the lock
    New->>DB: Take the lock and serve
```

- While the switch runs (while the new server starts), saves on the old server answer "try again in a moment" (`503` with `Retry-After`), and reads keep working.
- If provider writes are still running after 30 seconds, the old server keeps the database rather than leave a provider changed without its record; the new server gives up when its own wait ends.
- The old server never takes the database back: what it holds in memory may be older than what the new one saved. If the new server goes away without the database, the old one exits with an error and Render starts the service again with the current state.
- One-off commands such as `notesmcp --doctor` are still refused while a server holds the database.
- A release older than the database's schema refuses to start on it, so rolling back across a migration means restoring a copy taken before the upgrade.

!!! note "The first deploy after adding the setting"
    The server already running does not have the setting yet, so it does not hand over. Deploy that first change while the free instance sleeps (after about 15 minutes without requests), or expect that one deploy to fail as before.

### Connection limits

NotesMCP opens at most `NOTESMCP_DATABASE_POOL_MAX` connections (default `5`, allowed 1 to 50): one writer, the rest readers. Free Postgres plans allow few connections in total, so keep the default unless you have room.

### Backups

`notesmcp --backup` copies a SQLite file only and refuses on Postgres. Back up a Postgres database with its host's tools: `pg_dump`, or Supabase's own backups. See [Backups and upgrades](backups-upgrades.md#postgres).

## Connecting clients

Point every device and AI tool at the service's HTTPS address with its own key. For Claude Code, for example:

```bash
claude mcp add --transport http notesmcp https://notes.example.com/mcp --header "Authorization: Bearer YOUR_TOKEN"
```

Client flags change between releases; check [Connect an AI client](../getting-started/connect-ai.md) and your client's own documentation.
