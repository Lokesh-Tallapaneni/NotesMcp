# Backups and upgrades

This page covers what to back up, how to take and restore a backup, and how upgrades run, for a server or a desktop install. Do the restore drill once before you rely on your backups.

## What to back up

| What | Where | Backed up by |
|---|---|---|
| The database | `notes.db` in the data folder, or your Postgres database | `notesmcp --backup FILE` (SQLite); `pg_dump` or your host's snapshots (Postgres) |
| Attachments | `attachments/` beside the database, or `NOTESMCP_ATTACHMENTS_PATH` | Copy the folder |
| The master key | `master.key` in the config folder, or `NOTESMCP_MASTER_KEY` | Keep a copy **separately**, for example in a password manager |
| `config.toml` (optional) | The config folder | Copy the file; it holds settings such as the Settings › Network choice |

The database holds everything else: items, projects, tags, records, comments, the change log, API keys (stored only as SHA-256 hashes), the sign-in password (a scrypt hash), settings, and source credentials and webhook signing secrets (encrypted with the master key).

!!! danger "A backup without the master key cannot read source credentials"
    `notesmcp --backup` does not include the master key, and says so when it finishes. A copy restored without the key opens fine and your notes are all there, but every saved source credential (GitHub tokens, Notion keys and so on) is unreadable: those sources show as not connected until you enter their credentials again. Store the key apart from the backups, so that one stolen backup does not also hold the key to its credentials.

## Back up a SQLite database

`notesmcp --backup` writes a consistent copy of the database while the server keeps running:

```bash
mkdir -p ~/notes-backups
uv run notesmcp --backup ~/notes-backups/notes-2026-12-25.db
```

- The destination must be a new file; a backup never overwrites one.
- The folder must exist.
- It copies the database only, not `master.key` and not the attachments folder.
- It reads the same settings as the server (`NOTESMCP_SQLITE_PATH`, `NOTESMCP_CONFIG_DIR`, ...), so run it with the server's environment or it copies a different database.

Do not copy `notes.db` with `cp` while NotesMCP runs: the write-ahead log (`notes.db-wal`) may hold changes not yet in the file. `sqlite3 notes.db ".backup DEST"` is also safe.

### Schedule it

A daily cron job, keeping the copies off the server afterwards:

```bash title="crontab -e (as the user that runs NotesMCP)"
# m h dom mon dow  command
30 3 * * * cd /opt/notesmcp && NOTESMCP_CONFIG_DIR=/etc/notesmcp /usr/local/bin/uv run notesmcp --backup /var/backups/notesmcp/notes-$(date +\%F).db
```

In a crontab, `%` must be written `\%`. Copy `/var/backups/notesmcp` and the attachments folder to another machine or storage service, and delete old copies on your own schedule.

### Docker

```bash
cd notesmcp/deploy
docker compose exec notesmcp mkdir -p /data/backups
docker compose exec notesmcp notesmcp --backup /data/backups/notes-2026-12-25.db
docker compose cp notesmcp:/data/backups/notes-2026-12-25.db ./notes-2026-12-25.db
docker compose cp notesmcp:/data/attachments ./attachments
```

The master key is in `deploy/.env` (`NOTESMCP_MASTER_KEY`); keep a copy of it apart from these files.

### Render

Render disks have snapshots. Also copy the database off Render from the service **Shell** with `notesmcp --backup /data/notes-backup.db`, download it, and delete it from the disk afterwards.

## Postgres

`notesmcp --backup` refuses a Postgres database. Use your host's backups (Supabase and other providers keep their own), or `pg_dump`:

```bash
pg_dump --format=custom --schema=notesmcp --file=notesmcp-2026-12-25.dump "postgresql://notesmcp:YOUR_PASSWORD@db.example.com:5432/notesmcp"
```

NotesMCP keeps all its tables in the `notesmcp` schema, so that one schema is the whole database. Restore into an empty database with `pg_restore --dbname="postgresql://..." notesmcp-2026-12-25.dump`. Attachments are still files on the server's disk: back up that folder as well.

Postgres takes no automatic copy before schema upgrades, so take one yourself before every upgrade.

## Automatic copies before upgrades

When an upgrade changes the database schema, a SQLite database is first copied beside itself as `notes.db.pre-migrate-v<N>-<timestamp>.bak`. The newest copies are kept (by the timestamp in the name) and older ones deleted; `NOTESMCP_MIGRATION_BACKUPS_KEEP` sets how many (default 3, 1 to 50).

These copies are your way back from a bad upgrade. Copy one elsewhere before you rely on it, and do not delete them while you are unsure an upgrade went well. They are not a replacement for your own backups: they sit on the same disk as the database.

## The JSON export is not a backup

Settings › Data › **Download JSON** (or `GET /api/v1/export`) gives one JSON file with your items, projects, tags, records and more, for reading or moving data elsewhere. It leaves out change history, credentials, API keys, settings, agent messages and the attached files themselves, and there is no import. Restore from a database backup. See [Export](../guide/export.md).

## Restore drill

Do this once on a SQLite install before you need it:

1. Stop the server and every MCP client session that uses this database. A stdio session opens the same `notes.db` file and keeps writing to it after the web server stops.
2. Move `notes.db`, `notes.db-wal` and `notes.db-shm` aside (do not delete them yet).
3. Copy the backup to `notes.db` in the same folder.
4. If you are restoring the attachments too, move the current attachments folder aside (do not delete it yet) and put the backed-up folder in its place.
5. Make sure the server will use the same master key as before (the same `master.key` file or `NOTESMCP_MASTER_KEY`).
6. Start the server, open the web dashboard, and check a few items.
7. Run `notesmcp --doctor`. It checks the database takes a write, reports search index coverage, and reports any source whose credentials cannot be read with this master key. If the search index is out of sync, run `notesmcp --reindex`.
8. If this was only a drill, stop the server again, move the files from step 2 (and the attachments folder from step 4) back in place of the restored ones, and start the server and your MCP clients. Anything written while the backup was in use is lost, so do not keep working on it.

## Upgrading

Upgrades run their database migrations on the first start of the new version. Before any upgrade:

1. Take a backup (`notesmcp --backup`, or `pg_dump` on Postgres).
2. Read the [release notes](../release-notes.md) for anything that needs your action.
3. On SQLite, close every MCP client that starts its own `notesmcp` (a stdio session) and open it again after the upgrade. One left open keeps running the old version on the upgraded database, and automations and webhooks miss the record changes it makes. A headless packaged server installs updates by itself at `NOTESMCP_UPDATE_HOUR` (in `NOTESMCP_TIMEZONE`), and one already downloaded at any restart: close them before that hour and before every restart, also the one that switches `check_updates` off (below).

=== "Source install (uv)"

    ```bash
    cd /opt/notesmcp
    git pull
    uv sync                      # uv sync --extra postgres when you use Postgres
    sudo systemctl restart notesmcp-web
    ```

    Then run `uv run notesmcp --doctor` (on Postgres, stop the server first).

=== "Docker"

    ```bash
    cd notesmcp
    git pull
    cd deploy
    docker compose build --pull notesmcp
    docker compose up -d
    ```

    `up -d` recreates the container with the new image; the `/data` volume and `.env` are kept.

=== "Render"

    Push the new version to the branch Render deploys (or start a manual deploy). With a disk, Render stops the old instance before starting the new one. On Postgres, set `NOTESMCP_DATABASE_HANDOFF_WAIT_S` so the new instance takes over from the old one instead of being refused; see [Zero-downtime deploys](render-supabase.md#zero-downtime-deploys-on-postgres).

### Upgrading with Docker

The image is built from your copy of the repository, so an upgrade is `git pull` followed by a rebuild, as in the Docker tab above. If the new version changes the schema, the server copies the SQLite database to `/data/notes.db.pre-migrate-v<N>-<timestamp>.bak` before migrating.

### Packaged builds update themselves

The installed desktop app (Windows installer, Linux AppImage) checks for a new release once a day and downloads it. Before anything is installed, the download's SHA-256 is checked against the release's manifest, whose Ed25519 signature must come from the key built into the app; a package that fails is deleted, never installed, and Settings › Data says why.

| Build | What happens |
|---|---|
| Desktop app | Settings › Data › Updates shows the version and when it last checked. **Check now** checks at once; when a version is ready, **Install and restart** closes NotesMCP, installs it and opens it again. |
| Headless server (`--serve`, the service installed by `--install-service`) | A downloaded update is installed at `NOTESMCP_UPDATE_HOUR` (local time, 0 to 23, default 4), and the service starts the new version. |
| Source install or Docker | Not updated from inside the app; Settings › Data says to install a newer version. Use the steps above. |

To stop a packaged build from checking, switch off the `check_updates` job: `NOTESMCP_HOOKS_DISABLED=check_updates`, or in `config.toml`:

```toml
[hooks]
check_updates = false
```

### Rolling back

A NotesMCP older than the database's schema refuses to start on it, with a message saying a newer NotesMCP upgraded it. To go back to an older version after a migration:

1. Stop the server.
2. Restore the database copy taken before the upgrade (a `pre-migrate` copy or your own backup; on Postgres, your host's backup).
3. Start the older version.

Changes made after the upgrade are not in that copy.
