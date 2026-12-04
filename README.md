# NotesMCP

Personal task/notes system. Use it primarily through Claude (Code or Desktop) via an MCP server, with a small local web view on the side.

## Quick start

**You need:** Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and git.

1. **Install.** `git clone <this repository>`, then in the folder: `uv tool install .`
2. **Run.** `notesmcp --web`. It prints where to open the app and a one-time setup address.
3. **Choose a sign-in password.** Open that setup address on the same computer. (Or skip it: the master key signs in until you set one.)
4. **Connect Claude.** In the app: Settings -> MCP -> *Connect an AI tool*. It makes a key and shows the exact command or snippet to paste (details below under Claude Code wiring and Claude Desktop wiring).
5. **Add your sources.** Settings -> Sources: GitHub, Todoist, Azure DevOps, Notion, Dropbox, S3 or Google Drive (one section each below).
6. **Connect a phone.** Settings -> MCP -> *Connect a phone* shows a QR code for the Android app.
7. **Deploy** it on a server when you want it always on: see *Deploy* below.

`notesmcp` is one command whose mode is chosen by a flag:

- `notesmcp` - the stdio MCP server (what your MCP client spawns).
- `notesmcp --web` - the web app (dashboard, REST API, `/mcp` over HTTP) at http://127.0.0.1:8765.
- `notesmcp --doctor` - prints the redacted config, migrates the DB the server uses, and proves it can take a write (a probe that is rolled back). Safe on a fresh folder and on a live installation.
- `notesmcp --reset-password` - clears the sign-in password so the master key signs in again.
- `notesmcp --mint-key LABEL [--kind person|agent]` - makes an API key without opening the app.

## Configuration

Settings load (later wins): defaults → `~/.config/notesmcp/config.toml` (or `%APPDATA%\notesmcp\config.toml`) → `.env` in CWD → `NOTESMCP_*` env vars.

Common values:

- `NOTESMCP_SQLITE_PATH` (default: platform user-data dir).
- `NOTESMCP_TIMEZONE` (IANA name such as `Asia/Kolkata`; default: this computer's zone, or `UTC` when it cannot be found). The server's calendar day: what Today, overdue, due today, week starts and per-day counts mean, and what a date without an offset (`2026-11-20`, `tomorrow 9am`) refers to. Stored timestamps stay UTC or keep the offset a client sent. An unknown name stops startup; on Windows the `tzdata` package (a declared dependency) supplies the zone data. `GET /api/v1/nav/counts` reports it as `timezone`.
- `NOTESMCP_DISPLAY_TIMEZONE` (default: `NOTESMCP_TIMEZONE` when that is set, otherwise auto-detect via `tzlocal`, falling back to UTC). Only formats dates in server-rendered pages; it does not change which day the server calls today.
- `NOTESMCP_WEB_HOST` / `NOTESMCP_WEB_PORT` (defaults: `127.0.0.1` / `8765`).
- `NOTESMCP_TRUSTED_PROXIES` / `NOTESMCP_COOKIE_SECURE` (`auto`, `on`, `off`): reverse-proxy settings, see `deploy/README.md`.
- `NOTESMCP_LOG_LEVEL` (`DEBUG`/`INFO`/`WARNING`/`ERROR`; default `INFO`).
- `NOTESMCP_LOG_FORMAT` (`text` or `json`; default `text`).
- `NOTESMCP_IDEMPOTENCY_TTL_DAYS` (1 to 365; default `30`): how long an `idempotency_key` on item or project creation keeps returning the first result. Set it longer than the longest time a client queues creates offline before replaying them.

See `.env.example` for the full list.

### Credentials UI

You can also configure source credentials (GitHub PAT, Notion token, Azure DevOps PAT, Todoist API token, Dropbox / S3 / Google Drive secrets) from the dashboard at `/settings`, with values encrypted at rest in SQLite.

Quick start:

```bash
NOTESMCP_MASTER_KEY=<some-strong-passphrase>  # required to unlock the credential UI
NOTESMCP_SOURCES=local,github,notion,...      # which sources to wire up
uv run notesmcp --web
```

Then visit `http://127.0.0.1:8765/settings/login`, enter the master key, and fill in each source card. Then open **Settings → Access** and choose a sign-in password: from then on you type that password, the master key keeps encrypting your credentials, and `notesmcp --reset-password` (run on the server machine) falls back to the master key if you forget it. Hitting **Test & Save** runs the provider's health check before persisting — bad credentials are rejected inline, good ones are encrypted (Fernet + PBKDF2-SHA256 480k from your master key) and the affected source hot-reloads without a server restart.

**Env still wins.** If a source's env var is set (e.g. `NOTESMCP_GITHUB_TOKEN`), it overrides the UI-stored value — handy for deployments or one-off rotations. The field shows `✅ env` in that case.

**Access control.** `/settings/security` lets you configure an allowed-origin allowlist, allowed-IP/CIDR allowlist, and optionally require the master-key sign-in for the *whole* dashboard (not just `/settings`). Defaults are permissive (matches today's behavior) until you save restrictions.

**Escape hatch.** If you lock yourself out via misconfigured allowlists, set `NOTESMCP_DISABLE_GATING=1` in the server environment to bypass the middleware entirely. Every request logs a warning when this is active.

### Push notifications (webhooks)

`GET /api/v1/events` is a Server-Sent Events stream of changes (a delivery that lands, a sync that finishes) for clients that want push; it needs a key, or a browser signed in to Settings. Every dashboard page opens an EventSource on it (one per tab) and each change recorded by an agent, a person or another tab becomes a "N new changes · Show" notice on list pages; pages also refresh on focus and on a timer as a fallback. Each provider posts to its own webhook endpoint:

- **GitHub** (reference implementation): in your repo's **Settings → Webhooks**, add `https://<your-dashboard>/webhooks/github`, content-type `application/json`, secret = the value you save under "Webhook secret" on `/settings/github` (or `NOTESMCP_GITHUB_WEBHOOK_SECRET`). Select the `Issues` and `Pull requests` events. Deliveries are HMAC-SHA256 verified. Without a secret the endpoint refuses every delivery with `503 webhook_secret_required`, so a webhook only works once the secret is set. A delivery id is remembered for 7 days, so a replay is ignored even after a restart.
- **Notion / Azure DevOps / Todoist**: stubs in place; not wired yet. See `GitHubSource.handle_webhook` for the pattern.

SSE works through Cloudflare Tunnel, ngrok, or a reverse proxy that doesn't buffer `text/event-stream` (nginx: `proxy_buffering off` for `/api/v1/events`, as in `deploy/nginx.conf.example`). Public ingress is the operator's concern; this codebase only ships the receiver and event stream.

## Claude Code wiring

Add to your Claude Code MCP config:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp" }
  }
}
```

## Claude Desktop wiring

Edit `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp" }
  }
}
```

### Who a stdio session is

A stdio session is not the owner. Without a key it acts as a write-scope **agent** with its own
prefix, `stdio-<id>`, unique to that process: its edits go through the Inbox review and your agent
rules, admin tools such as `sync` are refused, and two sessions can message each other. To give a
session a specific identity, mint a key (Settings, or `notesmcp --mint-key`) and pass it:

```json
{
  "mcpServers": {
    "notesmcp": { "command": "notesmcp", "env": { "NOTESMCP_API_KEY": "nmcp_..." } }
  }
}
```

The session then has that key's prefix, scope and kind (a `person` key is not reviewed), checked
on every call as over HTTP; an invalid key stops the server at start, and a key revoked during the
session answers each call with `invalid_api_key`.

## Web view

```bash
notesmcp --web
```

Opens at http://127.0.0.1:8765, loopback only by default. To serve it to other devices (one central server, MCP over HTTP), follow `deploy/README.md`: API keys are required for remote callers, the server refuses a public bind with no key, and `NOTESMCP_REQUIRE_AUTH=1` / `NOTESMCP_TRUSTED_PROXIES` close the reverse-proxy gaps.

Pages: `/today`, `/inbox`, `/project/{id}`, `/tag/{name}`, `/search?q=...`, `/item/{id}`. Keyboard shortcuts: `j`/`k` move selection, `x` mark done, `e` snooze, `/` focus search.

### Hierarchy, dependencies and relationship pages

- **Parent / child.** Every item has at most one parent (`parent_id` on `update_item`, or the item page). Sources sync their own hierarchy: Azure DevOps (`Hierarchy-Reverse`), GitHub sub-issues, Todoist `parent_id`, and Notion relation properties. Notion uses the properties named `Parent item`, `Blocked by` and `Blocking` when the database has them; set `NOTESMCP_NOTION_PARENT_PROPERTY`, `NOTESMCP_NOTION_BLOCKED_BY_PROPERTY` and `NOTESMCP_NOTION_BLOCKING_PROPERTY` to use other relation properties (a name that is not a relation fails at startup).
- **Dependencies.** Azure predecessor/successor links, GitHub issue dependencies and Notion relations become "blocks" edges; Azure and GitHub related/duplicate links and GitHub "closes #N" become cross-links. Edges a source creates are replaced on every sync; edges you add by hand are never removed.
- **Unsynced references.** A parent or blocker that is outside what you sync (for example another team's epic) is stored as a faded placeholder with a link upstream, and becomes a normal item when it syncs.
- **Wikilinks.** `[[Note title]]` in a body links to the note with that title (case-insensitive); an unknown title offers to create the note, and a title shared by several notes links to a search. Mentions are recorded as `references` links and shown as "Mentioned in" on the target.
- **Pages.** `/tree` (collapsible outline with roll-up progress; keyboard arrows), `/map` (parents as boxes, arrows from blocker to blocked, click to trace, optional related links) and the item side panel. The MCP tool `item_relationships` answers "why is this blocked?".

## Search

One query syntax everywhere (MCP `find_items` with `text`, the console search box and the ⌘K palette):
`login page source:github project:"Billing" #urgent is:open assignee:me type:Bug due:overdue`.
Filters: `source:`, `project:`, `#tag` / `tag:`, `is:open|done|overdue|blocked|task|note|doing|snoozed|stale`,
`assignee:` (`me` or a name), `type:`, `state:`, `due:today|overdue|week|none`. A bad value for a known
prefix is reported, not ignored; an unknown `word:` stays plain text. A query with only filters lists
matches newest first.

The index covers title, body, external ids (`1117`, `#501`, `acme/web#501`), tags, project name and
provider metadata (state, type, assignee), with stemming ("running" finds "run"). Exact id or title
matches rank first, open and recently updated items are boosted, and every result has a highlighted
snippet. Results say which sources were searched and how fresh each is (`searched_sources`).

When nothing local matches, search also queries the providers live (`remote=auto`; `off` and `always`
are available): GitHub issue search, Azure DevOps WIQL `CONTAINS` on titles, Todoist `search:` filters, and Notion page search
limited to your database, under a 2.5 s limit and skipping any source near its rate limit. Hits come
back as `remote_hits` with `synced: false`; `import_remote` turns one into a normal item. Todoist
tasks are searched with its `search:` filter (open tasks only; completed tasks and comments are not
searchable that way). GitHub issue search allows 30 requests a minute, so repeated empty searches
are throttled by the rate-limit floor.

## API keys, scopes and who changed what

Keys have a scope: `read` (queries only), `write` (create, edit, message) and `admin` (also sync and
source management), and an optional expiry. Mint them in `/settings/security/api-keys` or with
`notesmcp --mint-key LABEL --scope read --expires-days 30`. Keys that existed before scopes keep
full (`admin`) access. A key without enough scope gets `403 insufficient_scope` over REST, MCP and
agent messaging alike.

The settings API (`/api/v1/settings/*`: access control, keys, master key, source credentials)
accepts either a Settings session (signed in with the master key; changes also need the CSRF
token) or an **admin** key; a `read` or `write` key gets `403 insufficient_scope`, and a caller
with neither gets `401 session_required` in JSON (the HTML `/settings/*` pages still redirect a
signed-out browser to the sign-in page).

Keys also have a kind, chosen when you mint them (`--kind agent|person`, the Kind choice in
Settings, or `kind` in `POST /api/v1/settings/api-keys`; default `agent`):

- **Agent**: an AI tool. Its changes wait for your review in the Inbox, show as "AI" in Activity,
  and the agent rules (hold edits to synced items, hold deletes and archives) apply to it. Holding
  edits to synced items is on by default; to let agents edit them again turn it off in Settings >
  Agents or `POST /api/v1/agents/rules {"rule": "hold_synced_edits", "enabled": false}`.
- **Person**: an app you use yourself, such as your phone. It behaves like the dashboard: its
  changes apply directly, are not queued for review, show as "You" in Activity and are never held
  by agent rules. Scope still applies (a `read` person key cannot write).

Keys minted before kinds existed are agents. An agent's change can be accepted or reverted by you
(the dashboard or a person key) or by an admin key that did not make it; the agent itself, and
other agent keys below admin, get `403 review_not_allowed`. Keep all (the accept-all call) is refused for every agent
key. `GET /api/v1/agents/whoami` (MCP `agent_whoami`) tells a key its own `scope` and `kind`.

Every item change records the key label and request id: the item page says "Edited by claude-laptop",
the Activity page names the actor, `get_item` returns `last_changed`, and the Agents page lists the
connected keys with their last activity.

## GitHub Issues backend

Use a GitHub repository's Issues as the storage. Each item is a GitHub issue, each project a milestone, and tags map to labels. A local SQLite cache mirrors the repo for fast reads and full-text search; writes go to GitHub first, then the cache. Pull updates with the `github_sync` MCP tool.

```bash
NOTESMCP_STORAGE_BACKEND=github
NOTESMCP_GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
NOTESMCP_GITHUB_OWNER=your-username-or-org
NOTESMCP_GITHUB_REPO=your-repo
# Multi-repo aggregation (when github is enabled via the multi-source
# aggregator): comma-separated list of `owner` or `owner/repo` values.
# Each `owner` expands via /users/{owner}/repos; each `owner/repo` is
# used directly.
# NOTESMCP_GITHUB_OWNERS=owner1,owner2/repo
# Optional:
# NOTESMCP_GITHUB_CACHE_PATH=/full/path/to/github_cache.db
# NOTESMCP_GITHUB_REQUEST_TIMEOUT=30.0
```

### Token

Create a fine-grained personal access token at
https://github.com/settings/personal-access-tokens with **Issues: Read and write** and (optionally) **Metadata: Read** for the target repository. Classic PATs with the `repo` scope also work but grant more access than this backend needs.

### What works

- Items map to issues (open/closed = task done/undone).
- Tags map to labels (created on demand via `get_or_create_tag`).
- Projects map to milestones (flat — milestone hierarchy isn't a GitHub concept; `parent_id` is stored only in the local cache).
- Dependencies, snooze, due dates, and archive are stored **only in the local cache** — GitHub has no first-class concept for them.
- Full-text search runs against the local cache (SQLite FTS5). Run `github_sync` to refresh after editing issues on GitHub.

### Sync model

- First sync: `github_sync` pulls all labels, milestones, and issues.
- Subsequent syncs use `since=last_sync_at` so only changed issues are fetched.
- Pull requests are skipped (the issues endpoint returns both).

### Caveats

- Cache local-only fields (`due_at`, `snoozed_until`, `archived`, `parent_id`, dependencies) are wiped if you delete the cache file.
- Rate limit: each sync touches ~3 endpoints + 1 request per pagination page. The adapter refuses to call when the rate limit hits zero; use `github_sync_status` to inspect the remaining count and reset time.
- Issues touched concurrently from inside and outside Claude can diverge until the next `github_sync`.

## Todoist backend

Use your Todoist account as the storage. Each item is a Todoist task, each project a Todoist project, and tags map to Todoist labels. A local SQLite cache mirrors your account for fast reads and full-text search; writes go to Todoist's Sync API first (one command per write), then the cache. Pull updates with the `todoist_sync` MCP tool.

```bash
NOTESMCP_STORAGE_BACKEND=todoist
NOTESMCP_TODOIST_TOKEN=your_personal_api_token
# Optional:
# NOTESMCP_TODOIST_CACHE_PATH=/full/path/to/todoist_cache.db
# NOTESMCP_TODOIST_REQUEST_TIMEOUT=30.0
```

### Token

Get your Personal API token from Todoist Settings → Integrations → Developer → API token. The token grants full access to your account (it is the credential — keep it secret, don't paste it in chat).

### What works

- Items map to Todoist tasks (`content` → title, `description` → body, `checked` → done).
- Tags map to Todoist labels (created on demand via `get_or_create_tag`).
- Projects use native parent_id hierarchy — sub-projects survive round-trip.
- Priorities 2/3/4 surface as synthetic tags `p3` / `p2` / `p1` (Todoist priority 4 = urgent → our `p1`). Priority 1 (default) gets no tag.
- Sections surface as synthetic tags `section:<name>`.
- Subtasks collapse to local dependencies (parent blocks child, `source='subtask'`).
- User-added dependencies, snooze, archived flag are stored **only in the local cache**.
- Full-text search runs against the local cache (SQLite FTS5). Run `todoist_sync` to refresh after editing in Todoist directly.

### Sync model

- First sync: `todoist_sync` pulls all projects, labels, sections, and tasks.
- Subsequent syncs use Todoist's native `sync_token` for incremental fetch (only changed entities).
- Pull requests, archived projects: handled per Todoist's response.

### Caveats

- Comments (task notes) are not synced.
- Priority/section changes do not round-trip to Todoist — synthetic tags are derived during sync, not pushed back. Toggling `p1` locally won't change the task's priority in Todoist.
- Recurring tasks: we store only the next occurrence. When you complete a recurring task in Todoist, it auto-advances on the server; our next `sync()` picks up the new date.
- Subtask hierarchy collapses to a chain of dependencies; deeply nested trees become linear blockers.
- Local-only fields (`snoozed_until`, `archived`, user-added deps) are lost if the cache file is deleted.
- Rate limit: ~450 partial-sync requests per 15 minutes per user; the adapter refuses calls when the limit hits zero (check `todoist_sync_status`).

## Azure DevOps backend

Use an Azure DevOps project's Boards work items as the storage. Each item is a work item, each project an area path, and tags map to work-item tags. A local SQLite cache mirrors the project for fast reads and full-text search; writes go to the REST API first, then the cache. Pull updates with the `azure_sync` MCP tool.

```bash
NOTESMCP_STORAGE_BACKEND=azure
NOTESMCP_AZURE_ORG=your-organization
NOTESMCP_AZURE_PROJECT=your-project
NOTESMCP_AZURE_TOKEN=your_personal_access_token
# Optional:
# NOTESMCP_AZURE_CACHE_PATH=/full/path/to/azure_cache.db
# NOTESMCP_AZURE_REQUEST_TIMEOUT=30.0
```

### Token

Create a Personal Access Token at `https://dev.azure.com/{org}/_usersSettings/tokens` with **Work Items: Read & Write** scope. The token is used as HTTP Basic auth — keep it secret.

### What works

- Items map to work items (`System.Title` → title, `System.Description` → body, state → done).
- Tags map to work-item tags (semicolon-separated `System.Tags`).
- Projects map to area paths — hierarchical, so sub-projects round-trip.
- New items are always created as the `Task` work-item type.
- Full-text search runs against the local cache (SQLite FTS5). Run `azure_sync` to refresh.

### Sync model

- First sync: `azure_sync` pulls all area paths and work items.
- Subsequent syncs use a WIQL query filtered on `System.ChangedDate` so only changed work items are fetched.
- Done/undone maps to the project's work-item-type state categories (Completed → done).

### Caveats

- Dependencies, due dates, snooze, and the archived flag are stored **only in the local cache** — Azure DevOps has no portable equivalent. Lost if the cache file is deleted.
- Work-item type is always `Task` on create; Bug / User Story / etc. are not surfaced.
- State mapping uses category heuristics; an unusual custom process may need adjustment.
- No native search — search is local FTS over the cache.

## Notion backend

Use a Notion database as the storage. Each item is a page in that database; fields map to database properties (`Body`, `Done`, `Tags`, `Project`, `Due`, plus the database's title property). A local SQLite cache mirrors the database for fast reads and full-text search; writes go to the Notion API first, then the cache. Pull updates with the `notion_sync` MCP tool.

```bash
NOTESMCP_STORAGE_BACKEND=notion
NOTESMCP_NOTION_TOKEN=your_integration_token
NOTESMCP_NOTION_DATABASE_ID=your_database_id
# Optional:
# NOTESMCP_NOTION_CACHE_PATH=/full/path/to/notion_cache.db
# NOTESMCP_NOTION_REQUEST_TIMEOUT=30.0
```

### Setup

1. Create an internal integration at `https://www.notion.so/my-integrations` and copy its token.
2. Create (or pick) a database, open it as a full page, and **share it with the integration** (`•••` menu → Connections).
3. Copy the database ID from its URL (the 32-character hex string).

On first connect the adapter inspects the database schema and adds any missing `Body` / `Done` / `Tags` / `Project` / `Due` properties automatically.

### What works

- Items map to pages (title property → title, `Body` rich-text → body, `Done` checkbox → done).
- Tags map to the `Tags` multi-select; projects to the `Project` select (flat).
- `Due` date round-trips. Archiving an item archives the Notion page.
- Full-text search runs against the local cache (SQLite FTS5). Run `notion_sync` to refresh.

### Sync model

- First sync: `notion_sync` pulls every page in the database (cursor-paginated).
- Subsequent syncs filter on `last_edited_time` so only changed pages are fetched.

### Caveats

- `Item.body` maps to a `Body` rich-text property, not page block content — rich page bodies edited in Notion are not synced.
- Projects are a flat `Project` select; hierarchy is not represented.
- Renaming a project or tag locally does not retroactively rename the option on already-written Notion pages until those pages are next updated.
- Dependencies and snooze are stored only in the local cache — lost if the cache file is deleted.
- The integration must be explicitly shared with the target database.

## Blob backends (Dropbox / S3 / Google Drive)

Store the entire dataset as a single JSON file in a cloud blob store. The whole document (items, projects, tags, dependencies) is serialized to one blob; a local SQLite cache holds a working copy for fast reads and full-text search. Every write re-uploads the blob; `blob_sync` re-downloads it.

Because the JSON format is fully under our control, **every feature works** — project hierarchy, dependencies, due dates, snooze, archived — unlike the SaaS backends which have model mismatches.

### Dropbox

```bash
NOTESMCP_STORAGE_BACKEND=dropbox
NOTESMCP_DROPBOX_APP_KEY=your_app_key
NOTESMCP_DROPBOX_APP_SECRET=your_app_secret
NOTESMCP_DROPBOX_REFRESH_TOKEN=your_refresh_token
# Optional:
# NOTESMCP_DROPBOX_PATH=/notesmcp.json
```
Create an app at `https://www.dropbox.com/developers/apps` (scoped access, `files.content.write` + `files.content.read`) and get a refresh token through the offline OAuth flow (`token_access_type=offline`). NotesMCP trades the refresh token for short-lived access tokens itself and renews them before they expire.

### Amazon S3

```bash
NOTESMCP_STORAGE_BACKEND=s3
NOTESMCP_S3_BUCKET=your-bucket
NOTESMCP_S3_REGION=us-east-1
NOTESMCP_S3_ACCESS_KEY_ID=AKIA...
NOTESMCP_S3_SECRET_ACCESS_KEY=your_secret
# Optional:
# NOTESMCP_S3_KEY=notesmcp.json
```
Requests are signed with AWS Signature V4 (no boto3 dependency). The IAM principal needs `s3:GetObject` and `s3:PutObject` on the object.

### Google Drive

```bash
NOTESMCP_STORAGE_BACKEND=gdrive
NOTESMCP_GDRIVE_CLIENT_ID=your_oauth_client_id
NOTESMCP_GDRIVE_CLIENT_SECRET=your_oauth_client_secret
NOTESMCP_GDRIVE_REFRESH_TOKEN=your_refresh_token
NOTESMCP_GDRIVE_FILE_ID=the_drive_file_id
```
Create an empty file in Google Drive to hold the document and copy its ID from the URL. The refresh token (offline access) needs `drive.file` scope for that file; NotesMCP exchanges it for access tokens and renews them.

### Caveats

- **Last-writer-wins:** two devices writing concurrently — the later upload overwrites the earlier. The blob is replaced wholesale on every write.
- The entire dataset is re-uploaded on every write — fine for personal scale (hundreds of items), not for tens of thousands.
- Google Drive: you must pre-create the file and supply its ID.
- No server-side search — everything runs against the local cache.

## Sync limits

Provider syncs (GitHub, Notion, Azure DevOps) store each page as it arrives, oldest change first, and
remember how far they got. A run stops at `NOTESMCP_SYNC_MAX_ITEMS_PER_RUN` (default 5000) items or
`NOTESMCP_SYNC_DEADLINE_SECS` (default 120) seconds, reports `partial`, and the next run resumes, so a
30,000-item project fills in over a few runs in bounded memory. Rebuilding a source clears its progress.

## MCP tool sets and errors

Every tool schema is loaded into each agent session (the full set is about 70 KB). Set
`NOTESMCP_MCP_TOOLSET` to publish less: `full` (default), `core` (26 everyday tools, including
every tool the server instructions name; about a third smaller) or `search` (three discovery tools: `search_tools`, `describe_tools`, `run_tools`; a few KB).
List tools accept `compact=true` for a short body preview, and `find_items` pages with
`cursor=next_cursor` (each item exactly once, even while other sessions write).

Structured records (record types a project defines, such as Company, Job and Contact, with typed
fields, references between records and a unique key) add four tools to the `full` set:
`record_types` (what types exist, then one type's fields), `find_records` (small pages of
compact rows, filters, related records), `write_record` (create, update or upsert on the key) and
`link_record` (link a record to a note or task). A rule break is a `validation` error whose
`details.errors` lists every problem as `{path, rule, expected, received, options}`.
`NOTESMCP_RECORDS_MAX_RESPONSE_CHARS` (default 20000) caps one read; a bigger one comes back
empty with `error.code` `too_large` and a hint naming the filter or limit to add. Types are
defined and edited over HTTP (`POST /api/v1/record-types/manage`). Design: `claudedocs/record-schemas-design.md`.

Records also have pages: **Records** in the sidebar (`/records`) lists every project's types; a type opens as a table with search and a New record form; a record shows its fields, what points at it and the notes linked to it; the schema editor (`/records/<project>/<type>/schema`) changes fields, shows the version history and lists the records that break the type. A type in report mode saves a record that breaks a rule and lists it as needing a fix; enforce mode refuses it, and switching to enforce is refused while any record breaks the type. A rejected write is kept with its input in a failure log, so it can be fixed and sent again; the same mistake by the same caller is one entry with a count, and entries age out after `NOTESMCP_RECORDS_FAILURE_RETENTION_DAYS` (default 30) days. Records whose text fields match also turn up as a Records group on the search page (`/api/v1/record-search?q=`, HTTP only, so the MCP `find_items` text search is unchanged); an agent searches one type with the `q` argument of `find_records`.

Every error has one shape, `{"code", "message", "details"}`:

| Code | HTTP | Meaning |
|---|---|---|
| `not_found` | 404 | no such item, project or message |
| `validation` | 422 | bad input, including an unknown or missing argument; `details` names the field |
| `conflict` | 409 | the item changed since you read it (`expected_updated_at`; `details.current_updated_at` is the value to re-read against) or a uniqueness rule |
| `cycle_detected` | 409 | the dependency or parent would form a loop |
| `blocked_by_dependencies` | 409 | the task has open blockers; `details.blocker_ids` |
| `read_only` | 400 | the item lives in a source that does not allow this write |
| `source_not_configured` | 400 | the source has no credentials |
| `not_aggregator` | 400 | the feature needs the multi-source server |
| `unknown_source` | 404 | no source with that name |
| `adapter_error` | 503 | the provider or database failed |
| `insufficient_scope` | 403 | the API key's scope (read, write, admin) is too low |
| `already_reviewed` | 409 | the change was accepted or reverted already (a revert refused because the item changed since is a plain `conflict`) |
| `held_by_rule` | 403 | one of your agent rules held an agent's change; `details.rule` names it |
| `review_not_allowed` | 403 | an agent tried to accept or revert its own change, review with a non-admin key, or accept all |
| `browser_request_refused` | 403 | a keyless loopback request whose `Host` is not this machine, or a write a browser marks as cross-site (`NOTESMCP_ALLOWED_HOSTS` adds hosts) |
| `csrf_blocked` | 403 | a cookie-bearing browser request without `X-Requested-With: NotesMCP` or a JSON body |
| `no_api_keys` | 401 | remote caller and no key has been minted yet |
| `missing_api_key` | 401 | no `Authorization: Bearer nmcp_...` header |
| `invalid_api_key` | 401 | unknown, revoked or expired key |
| `rate_limited` | 429 | too many requests from this client; `details.retry_after` is the wait in seconds |

## Working with item IDs

In v1, MCP tools accept **full 26-character ULIDs only**. Every tool response includes the ID — copy it back into subsequent calls. Short-ID prefix resolution is deferred to a v2 spec when a non-Claude UI needs to accept short prefixes.

## Data store

A single SQLite file at `NOTESMCP_SQLITE_PATH`. Back it up by copying the file when nothing is running (or copy `*.db` + `*.db-wal` + `*.db-shm` together).

`notesmcp --doctor` prints the resolved config (with secret-named fields redacted), runs migrations on the database the server itself uses, and tries an item write that it always rolls back, so a damaged schema is reported instead of failing later. It is the first thing to run when something looks off, and it is safe to run before the first start and while the server is running. If it reports that the database cannot take a write and the database holds no data, delete the file (and its `-wal` and `-shm` files) and run it again; otherwise restore a backup.

## Architecture

Ports-and-adapters. The domain core in `src/notesmcp/core/` does not import anything from `adapters/`, `mcp_server/`, or `web/`. Delivery layers — MCP server and FastAPI web — both consume the same `ItemService` constructed by `bootstrap.py`. Storage is pluggable via the `StorageAdapter` Protocol; SQLite is the only v1 implementation. Future backends (Notion, Supabase, etc.) drop into the same Protocol and must pass the conformance suite in `tests/adapters/_conformance.py`.

## Deploy (single-host Linux, personal use)

Meant for a small VPS, single user, single process. Not multi-tenant.

**systemd unit** (`/etc/systemd/system/notesmcp-web.service`):

```ini
[Unit]
Description=NotesMCP web view
After=network.target

[Service]
User=notesmcp
WorkingDirectory=/opt/notesmcp
# master.key is read from (or first written to) this directory.
Environment=NOTESMCP_CONFIG_DIR=/etc/notesmcp
Environment=NOTESMCP_TRUSTED_PROXIES=127.0.0.1
ExecStart=/usr/local/bin/uv run notesmcp --web
Restart=on-failure
RestartSec=3
# One worker: SQLite + WAL + per-source asyncio.Lock is not multi-worker safe.

[Install]
WantedBy=multi-user.target
```

**Reverse proxy** (nginx / Caddy / Traefik) on the same box: set `NOTESMCP_TRUSTED_PROXIES=127.0.0.1` (the proxy's address; `NOTESMCP_TRUST_PROXY_HEADERS=1` is the older same-box switch) so the server reads the visitor's address and `https` from the proxy's `X-Forwarded-For` / `X-Forwarded-Proto`. Without either, a request that carries forwarded headers is treated as remote: it needs an API key and is never mistaken for loopback, but every visitor shares the proxy's address for rate limits and the sign-in cookie is not marked `Secure` (unless `NOTESMCP_COOKIE_SECURE=on`). See `deploy/README.md`.

**Backup** (SQLite WAL-safe — do NOT `cp` while running):

```bash
sqlite3 "$NOTESMCP_SQLITE_PATH" ".backup /var/backups/notesmcp-$(date +%F).db"
```

Restore is `cp /var/backups/notesmcp-YYYY-MM-DD.db "$NOTESMCP_SQLITE_PATH"` with the service stopped.

**Master-key rotation** — the encrypted credentials in the DB are pinned to the master key. Rotate via `/settings/security/master-key` from the UI; the transaction re-encrypts every stored credential atomically and swaps the on-disk key file. Old session cookies are invalidated automatically.

**Signing out** of Settings revokes every browser session (sessions share an epoch stored in the database; the cookie is a signature, so revoking one means revoking all). Settings > Access > **Sign out everywhere** does the same on purpose, for example after losing a device; API keys are unaffected.

- If you ALSO set `NOTESMCP_MASTER_KEY` in the environment, that always wins over the file. Rotating from the UI leaves the env var stale, so remove it first (or the app boots on the old key).
- Run `notesmcp --doctor` after rotation — it verifies the key resolves and credentials decrypt.

**API key rotation** — mint a new key at `/settings/security/api-keys`, copy the secret shown once, update every MCP client / agent to use the new bearer, then revoke the old one from the same page. Keys are stored as `sha256(secret)` so a DB snapshot never leaks the raw token.

**Recovery from stale sync** — if a source's `last_sync_age` grows unbounded and the sync-now pill shows `error`, check the process logs for `bg_task_failed`; the error class is in `extra.exc_class`. Common cause: rotated OAuth token — re-authenticate at `/settings/security/{source}` and the next sync cycle picks up.

## Deployment constraints

**Run exactly one worker process.** These stores are all in-process; a second
worker would silently see its own private copy of each and break the
guarantees they carry:

- SSE subscriber registry (dashboard push, `MAX_SSE_SUBSCRIBERS` cap) —
  events fan out only to subscribers on the same worker.
- Agent `WakeRegistry` — `agent_recv(wait_secs>0)` on one worker misses
  `agent_send` calls that hit another worker.
- Rate-limit counters (`RateLimitMiddleware` in-memory backend) — a
  600 req/min ceiling becomes N × 600 across N workers.
- Login backoff (`_LOGIN_FAILURES`) — brute-force protection resets per
  worker.
- Verified-API-key cache (`_VERIFY_CACHE`) — each worker builds its own
  cache; revoke() only clears the caller's worker.
- Console-render summary cache (`SummaryCache`) — every worker caches
  independently.

The `notesmcp --web` entrypoint pins `workers=1`; if you front it with PM2
keep `exec_mode: "fork"` (the default in `ecosystem.config.cjs`), not
`"cluster"`. Scaling past one worker requires a Redis-backed
`RateLimitBackend`, out-of-process SSE fanout, and a shared wake registry —
none of which are implemented today.

`htmx` is vendored at `src/notesmcp/web/static/htmx.min.js` (verified against
the upstream SRI hash at vendoring time) so the dashboard works fully offline.
## Development

```bash
uv sync --extra dev
uv run pre-commit install
uv run pytest
uv run ruff check .
uv run mypy
```

Pre-commit runs ruff (with `--fix`), ruff-format, mypy on `src/`, and detect-secrets.

## Postgres / Supabase backend (not used by the server)

> **Status:** the running server (`notesmcp`, `notesmcp --web`) stores everything in a local
> SQLite file and **refuses to start** with `NOTESMCP_STORAGE_BACKEND=postgres`, rather than
> quietly keeping your data on disk. Only `notesmcp --doctor` can open a Postgres schema. A
> Postgres-backed cache is a scale-path option (see `claudedocs/scale-path-decision.md`),
> not something to configure today. The notes below describe the legacy adapter.

To use the legacy Postgres adapter (doctor only), set:

```bash
NOTESMCP_STORAGE_BACKEND=postgres
NOTESMCP_POSTGRES_URL=postgresql://user:password@host:5432/dbname?sslmode=require
```

Supabase, Neon, Amazon RDS, Turso (via libSQL HTTP) and self-hosted Postgres all
work. **The URL is the credential** — encode SSL preferences via `?sslmode=...`
in the URL itself (hosted providers' copy-paste connection strings already
include `sslmode=require`).

### Platform note

The Postgres backend works on Linux and macOS. **On Windows it is unsupported
for the MCP stdio server** because `psycopg3` async requires Python's
`SelectorEventLoop`, while the MCP SDK's stdio transport requires
`ProactorEventLoop` for stdin handling — the two loop policies are mutually
exclusive on Windows. The web app (`notesmcp --web`) works with Postgres on
Windows because it doesn't read from stdin. If you need Postgres + MCP on
Windows, run inside WSL2.

### Pool sizing (optional)

```bash
NOTESMCP_POSTGRES_POOL_MIN=1     # default
NOTESMCP_POSTGRES_POOL_MAX=10    # default
```

### Schema

Migrations apply automatically the first time the adapter opens. Run
`notesmcp --doctor` to verify the schema version landed and that the redacted
config matches what you expect. The `NOTESMCP_POSTGRES_URL` is redacted in
`notesmcp --doctor` output so passwords never leak.

### Validation

If you set `NOTESMCP_STORAGE_BACKEND=postgres` without `NOTESMCP_POSTGRES_URL`,
the process fails fast at startup with a clear message. No lazy-fail on first
query.

## License

Private. No license declared.


