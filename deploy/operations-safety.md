# Operations and safety basics

What to keep safe, what happens if you lose it, what is exposed when you open the server to other devices, how long backups are kept, and the size limits. Everything here describes what the code does today; `tests/test_limits.py` fails if the limits table drifts from the code, and the tests named in each section pin the rest.

## 1. The master key

The master key is one secret, stored in a file called `master.key` in the NotesMCP config folder (or in the `NOTESMCP_MASTER_KEY` environment variable, which wins when set). `notesmcp --doctor` prints which of the two is in use and where the file is, and never prints the key.

**What depends on it**

| Depends on the master key | Does not depend on it |
|---|---|
| The credentials saved for sources (GitHub tokens, Notion keys, and so on), encrypted with it | Notes, tasks, projects and tags (stored as plain data in the database) |
| The browser session cookie, signed with it: a changed key signs every browser out | API keys (stored only as a SHA-256 hash) |
| | The sign-in password (stored as a scrypt hash) |

**Keep a copy.** Put the key somewhere other than this computer's data folder, such as a password manager. `notesmcp --backup FILE` does not include it, and says so when it finishes: a backup restored without the key can read your notes but not the saved source credentials.

**If the key is lost**
1. Nothing you wrote is lost, and the server still starts. Sources whose saved credentials can no longer be decrypted show as not connected, and the log names each affected source and field (never the value).
2. Create a new key (delete `master.key` and start the server, or set `NOTESMCP_MASTER_KEY`), sign in again, and enter each affected source's credentials again under Settings, Sources. Saving a source replaces the unreadable values.
3. `notesmcp --doctor` reports each affected source as "FAIL: its saved credentials cannot be read with this master key" until you have done that.

**Changing the key on purpose.** Settings, Master key re-encrypts every saved credential under the new key in one transaction, so a wrong key cannot half-change the store. This needs the current key.

Pinned by `tests/credentials/test_lost_master_key.py` and `tests/test_doctor.py` (S06 to S10).

## 2. Opening the server to other devices

By default the server listens on `127.0.0.1`, which only this computer can reach. Setting `NOTESMCP_WEB_HOST=0.0.0.0` (or an address on your network) opens it to everything that can reach this computer.

**What the server does when you open it**
- It refuses to start on a non-loopback address until at least one API key exists, unless `NOTESMCP_ALLOW_UNAUTHENTICATED_API=1` is set. Leave that unset. With it, a caller without a key acts as a reviewed write agent (its changes wait in Review; sync, sources and keys still need an admin key), and each new caller address is logged as a warning.
- The API (`/api/v1/*`) and MCP (`/mcp`) need an API key from any other computer: `Authorization: Bearer nmcp_...` or `X-NotesMCP-API-Key`. Keys have a scope (read, write, admin) and a kind (agent keys' changes wait for your review; person keys apply directly).
- With a public `https` address, apps can sign in with OAuth instead of a key. Anyone who reaches the server may ask to connect, but only you, signed in, can allow it: check the address the page says it returns to, because an app chooses its own name. An app gets read or write, never admin, on `/mcp` only, and Settings, API keys disconnects it at once. Changing the public address stops every app until it connects again.
- While managed agents exist (Agents page, New agent), this computer needs a sign-in too: an agent can run commands here, so a call from this computer no longer counts as you. The dashboard asks you to sign in (the page says why), scripts need a key, and adding the first agent asks for the sign-in first. Deleting the last agent restores the old behaviour.
- A person on another computer needs a sign-in to see pages: the sign-in password you set under Settings, Sign-in, or the master key while no password is set. Settings always asks for a sign-in, even on this computer.
- Sign-in attempts back off after failures and are rate limited per client. State-changing requests carry a same-origin marker, and cross-site and wrong-host browser requests are refused.
- Optional allow-lists (`allowed_ips`, `allowed_origins`) narrow who may connect further. An `allowed_ips` list also stops claude.ai, which calls from its own servers, until their addresses are on it.

**What it does not do**
- **No encryption in transit.** The server speaks plain HTTP. On a network you do not control, anyone on the path can read passwords, keys and notes. Use a private network or VPN such as Tailscale, or put a reverse proxy with HTTPS in front of it.
- **No second factor and no account recovery.** There is one owner. The recovery path is the command `notesmcp --reset-password` on the computer that runs it.
- **Data is not encrypted at rest.** Anyone with access to the data folder can read your notes. Only saved source credentials are encrypted.
- **No protection against a determined denial of service.** Rate limits stop casual abuse, not a flood.
- **Behind a reverse proxy**, `X-Forwarded-For` is only believed from peers you name in `NOTESMCP_TRUSTED_PROXIES` (or with `NOTESMCP_TRUST_PROXY_HEADERS=1` for a proxy on this computer). A misconfigured proxy that makes every request look local defeats the key gate.

**Recommended setup for a personal server:** keep it on `127.0.0.1` and reach it through a VPN or Tailscale address; if you must open it, set a sign-in password first, mint scoped keys per client, leave `NOTESMCP_ALLOW_UNAUTHENTICATED_API` unset, and never expose the port directly to the internet.

If you lock yourself out, `NOTESMCP_DISABLE_GATING=1` turns the checks off for one start. Use it on this computer only, and remove it afterwards.

## 3. Backups and how long they are kept

- **`notesmcp --backup FILE`** writes a consistent copy of the database and refuses to overwrite an existing file. It does not include `master.key` or the attachments folder.
- **Before an upgrade that changes the database layout,** the server copies the database next to itself as `notes.db.pre-migrate-v<version>-<timestamp>.bak`. The newest copies are kept and older ones are deleted. How many is the setting `NOTESMCP_MIGRATION_BACKUPS_KEEP` (default 3, allowed 1 to 50). "Newest" is decided by the timestamp in the name, not by the version number.
- These copies are your way back from a bad upgrade. Copy one elsewhere before you rely on it, and do not delete them by hand while you are unsure an upgrade went well.

Pinned by `tests/cache/test_migration_backup_retention.py`.

## 4. Size limits

Each limit is defined once in `src/notesmcp/core/limits.py` and enforced where the data comes in. A request over a limit is refused with a validation error (HTTP 422) that names the limit; nothing is cut off silently.

| Limit | Applies to | Value |
|---|---|---|
| `MAX_TITLE_CHARS` | Item title | 200 characters |
| `MAX_TAG_CHARS` | One tag name | 100 characters |
| `MAX_ASSIGNEE_CHARS` | Free-text assignee | 100 characters |
| `MAX_BODY_BYTES` | Item body (notes and tasks), through the web, the API and MCP alike | 262144 bytes (256 KiB) |
| `MAX_PROJECT_UPDATE_CHARS` | One project update | 2000 characters |
| `MAX_MESSAGE_BYTES` | One agent-to-agent message | 65536 bytes (64 KiB) |
| `MAX_ATTACHMENT_BYTES` | One uploaded attachment | 5242880 bytes (5 MiB) |
| `MAX_REQUEST_BYTES` | One request body; a larger one is refused before it is read (`413 too_large`, `details.limit_bytes`) | 8388608 bytes (8 MiB) |
| `MAX_REMOTE_IMAGE_BYTES` | A picture fetched for a note through the media proxy | 5242880 bytes (5 MiB) |
| `MAX_BLOB_BYTES` | The stored document of a Dropbox, S3 or Google Drive source | 26214400 bytes (25 MiB) |
| `MAX_REMOTE_ATTACHMENT_BYTES` | One Azure DevOps attachment downloaded through the attachment proxy | 26214400 bytes (25 MiB) |
| `MAX_WEBHOOK_BODY_BYTES` | An incoming webhook request | 1048576 bytes (1 MiB) |
| `MAX_RECORD_BYTES` | One record's stored data | 65536 bytes (64 KiB) |
| `MAX_FIELDS_PER_TYPE` | Fields in one record type | 60 fields |
| `MAX_FIELD_DEPTH` | Object and list fields nested in one record type | 10 levels |
| `MAX_RECORD_TYPES_PER_PROJECT` | Record types in one project | 50 types |
| `DEFAULT_PAGE_SIZE` | Rows a list returns when no `limit` is given (most item and change lists) | 100 rows |
| `MAX_PAGE_SIZE` | Largest `limit` those lists accept (a larger one is clipped) | 500 rows |
| `DEFAULT_MESSAGE_PAGE` | Agent messages one read returns by default | 50 messages |
| `MAX_MESSAGE_PAGE` | Largest agent-message page | 500 messages |
| `MAX_UNACKED_PER_PAIR` | Unread messages one agent may leave for another before sends are refused | 1000 messages |
| `MAX_TAGS_PER_CALL` | Tags added or removed in one call | 50 tags |
| `MAX_BULK_IDS` | Items one bulk action touches | 1000 items |
| `MAX_PURGE_IDS` | Archived items one permanent delete names | 500 items |
| `MAX_REVIEW_ROWS` | Changes one review page shows, and one Accept all batch | 500 changes |
| `MAX_FEED_ROWS` | Events one activity page shows | 200 events |
| `MAX_SAVED_VIEWS` | Saved views | 30 views |
| `MAX_SAVED_VIEW_NAME_CHARS` | A saved view's name | 60 characters |
| `MAX_RECORD_TYPE_NAME_CHARS` | A record type's name | 100 characters |
| `MAX_RECORD_HISTORY_PAGE` | Rejected record writes one history page shows | 100 rows |
| `MAX_RECORD_FAILURES` | Rejected record writes kept per type | 500 rows |
| `MAX_RECORD_CHANGES` | Changes kept in one record's History | 200 changes |

**File types.** Uploads are accepted as any type; the type is decided from the file's own bytes, not its name or the type the client claims. PNG, JPEG, GIF, WebP and PDF can be shown inline; SVG is deliberately never shown inline; everything else is a download. File names are reduced to a plain name (no folders, no control characters, at most 120 characters).

## 5. How many processes may use one database

- **Postgres: one server.** The server takes an advisory lock on the database; a second `notesmcp --web` on the same database refuses to start. Stdio MCP sessions cannot use Postgres on Windows (run them through `--web` with `--mcp-bridge`).
- **SQLite: one `--web` server, plus any stdio MCP sessions on the same file.** They share the data but not their in-memory state:
  - Timed syncs and scheduled jobs run in one process only (the lock file `<db>.background.lock`); when that process ends, another takes over on its next tick.
  - A message sent from another process is found by a waiting reader on its next look at the inbox, within 2 s (an agent run by this server: within 5 s), rather than at once.
  - A write waits up to 5 s while another process holds the write lock. After that it is refused with `503 database_busy` and a `Retry-After` header; nothing is half written, so the caller can simply try again.
- **One server per database is a design choice, not a gap.** The live updates browsers and phones receive, the per-source sync locks, agent wake-ups and the job runner all live in the server's memory; a second server would need a shared channel for each (on Postgres, `LISTEN/NOTIFY` and leases). One server covers a person's or a small team's use, so connect every client to it, and on Postgres let the advisory lock refuse a second one.

Pinned by `tests/storage/test_sqlite_busy.py`, `tests/web/test_database_busy_shape.py` and `tests/agents/test_messaging.py`.

## 6. Provider plugins are trusted code

`NOTESMCP_PLUGINS=1` loads every installed package that registers a provider in the
`notesmcp.providers` entry-point group. A plugin runs inside the server process, with the same
access as the built-in sources: it can read the database and the decrypted credentials of every
source. Install only plugins you would run as this server's own code. Leave the setting off
(the default) when you do not need one.

A plugin is checked when the server starts: a name or short code that clashes with a built-in
provider, a module that fails to import, or a capability declared without its methods (for
example `set_due` for "set due dates") stops startup and names the plugin.
