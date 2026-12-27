# Database

NotesMCP keeps everything in one database: your notes and tasks, the items synced from every source, saved source credentials, API keys, settings, the change log, agent messages and the search index. This page explains where that database lives, when to use SQLite or Postgres, how to move between them, and how schema upgrades run.

| | SQLite (default) | Postgres |
|---|---|---|
| Set up | Nothing: a file is created on first start. | A Postgres 16+ server and `NOTESMCP_DATABASE_URL`. |
| Good for | A desktop install, a VPS or a home server with a disk. | Hosts without a persistent disk (such as Render's free plan), or a managed database you already run. |
| Processes | One `--web` server, plus stdio MCP sessions on the same file. | One NotesMCP process at a time. |
| Backups | `notesmcp --backup FILE`, and automatic copies before upgrades. | Your host's tools (`pg_dump`, snapshots). |

## SQLite

### Where the file is

By default the database is `notes.db` in NotesMCP's data folder:

| System | Default path |
|---|---|
| Windows | `%LOCALAPPDATA%\notesmcp\notes.db` |
| macOS | `~/Library/Application Support/notesmcp/notes.db` |
| Linux | `~/.local/share/notesmcp/notes.db` (or under `$XDG_DATA_HOME`) |
| Docker image, Render Blueprint | `/data/notes.db` |
| Linux system service (`--install-service` as root) | `/var/lib/notesmcp/notes.db` |

Set `NOTESMCP_SQLITE_PATH=/full/path/to/notes.db` to put it elsewhere (or `NOTESMCP_DATABASE_URL=sqlite:///path/to/notes.db`). Settings › Data shows the database in use under **This server**.

Other files live beside the database:

| Beside `notes.db` | What it is |
|---|---|
| `notes.db-wal`, `notes.db-shm` | SQLite's write-ahead log, part of the live database. |
| `attachments/` | Uploaded files (move it with `NOTESMCP_ATTACHMENTS_PATH`). |
| `agents/` | Working folders of managed agents. |
| `caddy/` | Caddy's program and certificates, when Settings › Network uses your own domain. |
| `notes.db.pre-migrate-v<N>-<timestamp>.bak` | Copies taken before schema upgrades; see [Migrations](#migrations). |
| `notes.db.background.lock` | Marks which process runs the timed syncs and scheduled jobs. |

The master key is not here: it is in the config folder (`master.key`), or in `NOTESMCP_MASTER_KEY`. See [The master key](security.md#the-master-key).

### Several processes on one file

On SQLite, one `notesmcp --web` server and any number of stdio MCP sessions may use the same file. They share the data but not their in-memory state:

- Timed syncs and scheduled jobs run in one process only; when it ends, another takes over on its next tick.
- A write waits up to 5 seconds while another process holds the write lock. After that it is refused with `503 database_busy` and a `Retry-After` header. Nothing is half written, so the caller can try again.

When stdio sessions on the same machine use a central server, set `NOTESMCP_STDIO_BACKGROUND_SYNC=0` for them so they do not each run their own sync loop.

## Postgres

### Requirements

- Postgres **16 or newer**. NotesMCP refuses to start on an older server.
- The Postgres driver. The Docker images include it; for a source install run:

    ```bash
    uv sync --extra postgres
    ```

- A connection that keeps one session open: a direct connection or a session pooler. Transaction poolers are refused (a URL with port `6543`, or a host containing `-pooler`), because NotesMCP holds a lock for the life of its session.
- A database user that may create the schema `notesmcp`, or the schema created once for it:

    ```sql
    CREATE SCHEMA notesmcp AUTHORIZATION notesmcp;
    ```

    NotesMCP keeps all its tables in that schema, so the API roles of a host such as Supabase, which serve the `public` schema, never reach them.

### Connect

Set the URL in the environment (or `.env`, or `config.toml`):

```bash
NOTESMCP_DATABASE_URL=postgresql://notesmcp:YOUR_PASSWORD@db.example.com:5432/notesmcp?sslmode=require
```

`postgres://` works as well. The URL must name a host and a database; anything else stops startup with the forms allowed. NotesMCP never prints the password: `--doctor` and Settings show only the host and database name.

| Setting | Default | Meaning |
|---|---|---|
| `NOTESMCP_DATABASE_URL` | unset (the SQLite file) | `postgresql://<user>:<password>@<host>/<db>` or `sqlite:///<file>`. |
| `NOTESMCP_DATABASE_POOL_MAX` | `5` | Most connections opened (one writer, the rest readers), 1 to 50. |
| `NOTESMCP_DATABASE_HANDOFF_WAIT_S` | `0` | Seconds a starting server waits for the running one to hand the database over, 0 to 600. 0 refuses at once. See [Zero-downtime deploys](render-supabase.md#zero-downtime-deploys-on-postgres). |

### One server per database

On startup the server takes a Postgres advisory lock. A second NotesMCP on the same database is refused ("another NotesMCP server is using this database") until the first stops, unless both set `NOTESMCP_DATABASE_HANDOFF_WAIT_S`. One-off commands such as `notesmcp --doctor` are refused too while a server runs: stop the server first.

!!! note "Windows: stdio sessions cannot use Postgres"
    The Postgres driver needs a different event loop than the stdio MCP server on Windows, so `notesmcp` (stdio) refuses a Postgres database there. Run `notesmcp --web` on the database and point stdio-only AI tools at the packaged app's `--mcp-bridge`, which relays stdio to the running server, or run under WSL.

## Moving between SQLite and Postgres

`notesmcp db copy` copies every table from one database to another and checks the result.

1. Stop the server. The copy refuses to start while the desktop app runs on a SQLite file it reads or writes, while a server runs on the target SQLite file, or while any server uses the Postgres database.
2. Copy:

    ```bash
    # From the configured database (here SQLite) to Postgres
    uv run notesmcp db copy --to "postgresql://notesmcp:YOUR_PASSWORD@db.example.com/notesmcp"

    # And back, naming both sides
    uv run notesmcp db copy --from "postgresql://notesmcp:YOUR_PASSWORD@db.example.com/notesmcp" --to "sqlite:////srv/notes/notes.db"
    ```

    A SQLite URL is `sqlite:///` followed by the path: `sqlite:///notes.db` is relative to the current folder, `sqlite:////srv/notes/notes.db` is the absolute Linux path `/srv/notes/notes.db`, and `sqlite:///C:/notes/notes.db` is a Windows path.

    In Docker, run it in a one-off container while the server is stopped:

    ```bash
    docker compose stop notesmcp
    docker compose run --rm notesmcp notesmcp db copy --to "postgresql://notesmcp:YOUR_PASSWORD@db.example.com/notesmcp"
    ```

3. Read the report. It lists the row count of each table on both sides and exits with status 1 if any count differs.
4. Set the URL from the line that starts `Next, point NotesMCP at the copy: NOTESMCP_DATABASE_URL=...` (it shows `<password>` in place of the password), and start the server. When the target is another SQLite file, also remove `NOTESMCP_SQLITE_PATH` or set it to that same file: the Docker image sets it to `/data/notes.db`, and startup stops when the two settings name different files. In Docker, keep the target file on the `/data` volume.
5. Move the attachments folder too. The report names it and its size; attachments are files, not database rows.
6. If `NOTESMCP_SQLITE_PATH` now names another folder, move the `agents` folder there too, before you start the server. It holds the agents' own conversation files; an agent whose files are missing starts that conversation again without its memory.

What the copy does:

- Copies credentials, API keys, settings and the change log as they are, so the same master key still reads the credentials.
- Rebuilds the search index on the target.
- Refuses a target that already holds rows, unless you pass `--force`, which asks first and names how many rows it will delete.

## Migrations

The schema is upgraded automatically when NotesMCP starts, and by commands that open the database (`--doctor`, `--mint-key`, `--backup`, `--reindex`, `--reset-password`).

- **SQLite:** before applying an upgrade, the server copies the database beside itself as `notes.db.pre-migrate-v<N>-<timestamp>.bak`. It keeps the newest copies, decided by the timestamp in the name, and deletes older ones. How many is `NOTESMCP_MIGRATION_BACKUPS_KEEP` (default 3, allowed 1 to 50).
- **Postgres:** no automatic copy is taken. Take one with your host's tools before upgrading.
- **Going back:** a NotesMCP older than the database's schema refuses to start on it ("a newer NotesMCP upgraded it"). To roll back across a migration, restore a copy taken before the upgrade.

See [Backups and upgrades](backups-upgrades.md).

## Checking the database: `--doctor`

```bash
uv run notesmcp --doctor
```

It prints the resolved settings with secret fields redacted, says where the master key comes from, runs migrations on the database the server uses, and tries an item write that it always rolls back, so a damaged schema is reported now rather than later. It then makes a live call to each source that has credentials. It exits with status 1 if the database or any of those sources fails, so run it where the providers are reachable.

It is safe before the first start. On SQLite it can run while the server runs; on Postgres stop the server first.

If it reports that the database cannot take a write:

- and the database holds no data: delete the file (and its `-wal` and `-shm` files) and run it again;
- otherwise: restore a backup (on Postgres, your host's backup).

`--doctor` also reports how many items the search index covers and fails when it is out of sync; `notesmcp --reindex` rebuilds it.
