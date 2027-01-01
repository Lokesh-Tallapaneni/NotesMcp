# NotesMCP

Personal task/notes system. Use it primarily through Claude (Code or Desktop) via an MCP server, with a small local web view on the side.

**Documentation:** https://lokesh-tallapaneni.github.io/NotesMcp/

## Quick start

**You need:** Python 3.11 or newer, [uv](https://docs.astral.sh/uv/), and git.

1. **Install.** `git clone https://github.com/Lokesh-Tallapaneni/NotesMcp.git`, then in the folder: `uv tool install .`
2. **Run.** `notesmcp --web`. It prints where to open the app and a one-time setup address.
3. **Choose a sign-in password.** Open that setup address on the same computer. (Or skip it: the master key signs in until you set one.)
4. **Connect Claude.** In the app: Settings -> AI tools -> *Connect an AI tool*. It makes a key and shows the exact command or snippet to paste (details below under Claude Code wiring and Claude Desktop wiring).
5. **Add your sources.** Settings -> Sources: GitHub, Todoist, Azure DevOps, Notion, Dropbox, S3 or Google Drive (one section each below).
6. **Connect a phone.** Settings -> Phone shows a QR code for the Android app.
7. **Deploy** it on a server when you want it always on: see *Deploy* below.

`notesmcp` is one command whose mode is chosen by a flag:

- `notesmcp` - the stdio MCP server (what your MCP client spawns).
- `notesmcp --web` - the web app (dashboard, REST API, `/mcp` over HTTP) at http://127.0.0.1:8765.
- `notesmcp --doctor` - prints the redacted config, migrates the DB the server uses, proves it can take a write (a probe that is rolled back) and checks each configured source with its provider. Safe on a fresh folder and on a live installation.
- `notesmcp --reset-password` - clears the sign-in password so the master key signs in again.
- `notesmcp --mint-key LABEL [--kind person|agent]` - makes an API key without opening the app.

## Desktop app

The desktop app (`NotesMCP.exe` on Windows, an AppImage on Linux) runs the same server with a window and a tray icon, so no Python or terminal is needed.

- **Open** it like any app. The window shows the same pages as the browser; closing it keeps NotesMCP running in the tray (**Open NotesMCP**, **Settings**, **Quit**).
- **One copy runs.** Opening it again brings the running window forward. If another program already uses port 8765, it takes the next free port and saves it in `config.toml`.
- **First run.** The window opens Setup: a sign-in password, then **who can reach this NotesMCP** (this computer only, the default; your home network, which makes the phone's key and shows its QR code; or the internet, which always needs HTTPS and a key), **start when I sign in**, and the text to connect an AI tool (no key on this computer; a key for another computer, whose changes wait in Review unless you tick *Apply its changes directly*). Change these later in Settings › Access; the desktop app restarts itself to apply a new choice, `notesmcp --web` asks you to restart it. The choice is saved in `config.toml` (`web_host`, `access_mode`, `public_url`, `internet_via`); `NOTESMCP_WEB_HOST` in the environment overrides it, and Settings then says so.
- **Flags.** `--background` starts with only the tray icon, `--serve` runs the server without a window (for a service), `--quit` stops the running app. Every other flag (`--doctor`, `--mint-key`, ...) works as for `notesmcp`; on Windows use `notesmcp-cli.exe` beside it for flags that print.
- **AI tools that only speak stdio.** `--mcp-bridge` relays MCP on stdin/stdout to the running NotesMCP's `/mcp` (Windows: `notesmcp-cli.exe --mcp-bridge` beside `NotesMCP.exe`; Linux: `NotesMCP.AppImage --mcp-bridge`). If NotesMCP is not running it starts it (the desktop app in the background, or the systemd service) and waits up to 20 seconds; it never opens your notes itself. Its changes wait in Review, like any keyless tool on this computer. For another computer add `--url https://notes.example.com` and the key in `NOTESMCP_BRIDGE_KEY` (or `--key`); a plain `http://` address other than this computer is refused, because the key would cross the network readable (`--insecure` allows it on a network that is yours alone). Settings › Access › Connect an AI tool › **A stdio-only client** gives the ready-to-paste entry.
- **A Linux server** (no desktop): `./NotesMCP.AppImage --setup` asks the setup questions in the terminal (password, who can reach it, a first key shown once). `sudo ./NotesMCP.AppImage --install-service` does every step at once: a `notesmcp` user, the program in `/opt/notesmcp`, your data in `/var/lib/notesmcp`, the setup questions, and a systemd unit that restarts it and starts at boot (it runs without FUSE). Without `sudo` it installs a user service (`systemctl --user`, kept running after you log out) with your normal folders. `--uninstall-service` stops and removes it and keeps your data; add `--delete-data` to remove that too. `scripts/smoke/linux_service_smoke.sh` tests all of this in a container.
- **The internet.** Internet mode always needs HTTPS and a key or a sign-in. NotesMCP then opens a second port on this computer, `public_port` (default 8766), where every caller counts as remote whatever its address or forwarding headers say; point a tunnel (Cloudflare Tunnel, Tailscale Funnel, a reverse proxy) at `http://127.0.0.1:8766` and enter the https address it gives you. The main port keeps trusting programs on this computer. With **My own domain** (Windows, or a Linux service installed as root), saving checks that the domain resolves and downloads [Caddy](https://caddyserver.com) once from the NotesMCP release, trusted only through the signed manifest; NotesMCP then runs Caddy, which gets and renews a free certificate on ports 80 and 443 (forward both on your router) and proxies to the public port. Settings › Access says when HTTPS is not running and why. `caddy_internal_ca = true` in `config.toml` uses Caddy's own certificate authority instead (for testing or a private network).
- **No window engine** (no WebView2 on Windows, no WebKitGTK on Linux): it opens your browser at the same address instead and says so once.
- **Where things are.** Your notes, `master.key` and `config.toml` stay in the same folders as with `notesmcp` (never in the install folder); a windowed run logs to `logs/notesmcp.log` beside the database.
- **Updates.** The installed app checks GitHub Releases once a day and downloads a newer version in the background. Before anything is installed, the download is checked against the release's `release-manifest-<os>.json`, a list of every file's SHA-256 signed with the NotesMCP release key (Ed25519; the public half is built into the app). A download that does not match, or a list signed by another key, is deleted and Settings › Data says why. A verified update shows **Update X ready · Install** in the sidebar and **Install and restart** in Settings › Data; otherwise it installs on the next start. A server run with `--serve` installs at `update_hour` (default 4, local time) and systemd starts the new version. Before a newer version upgrades the database it copies it to `notes.db.pre-migrate-v<N>-<time>.bak` (the last three are kept); if an upgrade fails, NotesMCP does not start and its message names that copy. Going back to an older version is manual: install it and put the copy back as `notes.db`.
- **Uninstall.** Windows *Apps & features* removes the program and keeps your data. Settings › Data › **Uninstall NotesMCP** does the same, or, with **Also delete my notes and settings**, deletes the files NotesMCP made (the database and its copies, attachments, logs, `config.toml`, `master.key`; never other files in those folders) after you type the number of local items it would delete. On Linux it removes the AppImage.
- **Build it yourself:** `uv run --extra build python scripts/release.py build` writes `dist/NotesMCP/` (it bakes in the public release key, so make one first with `release.py keygen`).

### Releasing

A tag `vX.Y.Z` matching `pyproject.toml` runs `.github/workflows/release.yml`: it builds on Windows and on Ubuntu 22.04, packs with [Velopack](https://velopack.io) `vpk` 1.2.161 (installer, full package and a delta from the last release), signs each platform's manifest with the `RELEASE_SIGNING_KEY` secret, builds and signs the Android APK, and uploads everything to the GitHub Release. A pull request that touches the release files builds it all with throwaway keys and publishes nothing.

Before a tag, set the same version in `pyproject.toml` and as `versionName` in `android/app/build.gradle.kts`, and raise `versionCode` there by one: Android refuses an update whose code is lower. The APK needs two secrets: `ANDROID_KEYSTORE_BASE64` (a PKCS12 keystore with one key, in base64) and `ANDROID_KEYSTORE_PASSWORD`.

The desktop app by hand, on each platform:

```bash
uv run --extra build python scripts/release.py keygen        # once; keeps the key in ~/.config/notesmcp/release-signing.key
uv run --extra build python scripts/release.py build --update-source https://github.com/<owner>/<repo>
vpk download github --repoUrl https://github.com/<owner>/<repo> --outputDir Releases/<win|linux>   # for a delta
uv run --extra build python scripts/release.py pack          # vpk pack + Caddy archive + release-manifest-<os>.json
gh release upload vX.Y.Z Releases/<win|linux>/*
```

`pack` also adds the pinned Caddy archive (`caddy-win.zip` or `caddy-linux.tar.gz`, checked against Caddy's published SHA-512 list) so the own-domain option can fetch it from the release. On Linux, `vpk` needs `squashfs-tools` and `zstd`. Never lose or replace the release key or the Android keystore: installed copies only accept updates signed by the key they were built with. `--update-source` also takes an http feed or a folder, which is how an update can be tried locally.

## Configuration

Settings load (later wins): defaults → `config.toml` in the config directory → `.env` in the current working directory → `NOTESMCP_*` env vars.

- The config directory is `NOTESMCP_CONFIG_DIR` when set, otherwise `~/.config/notesmcp` on Linux, `~/Library/Application Support/notesmcp` on macOS and `%LOCALAPPDATA%\notesmcp` on Windows (`master.key` lives there too). Keys in `config.toml` are the setting names in lower case without the prefix, for example `web_port = 9000` or `timezone = "Asia/Kolkata"`. A missing file is fine; a file that is not valid TOML, an unknown key or a value of the wrong type stops startup with an error naming the file. Source credentials work the same way (`todoist_token = "..."` for `NOTESMCP_TODOIST_TOKEN`), and the environment, `.env` and `config.toml` all win over a value saved on the Settings page.
- `.env` is read from the directory the process starts in. An MCP client that spawns `notesmcp` chooses that directory, so a stdio server reads whatever `.env` sits in the client's directory, or none. Put settings for stdio sessions in `config.toml` or in the client's `env` block. At startup the log names the `config.toml` and `.env` files it read (paths only).
- `NOTESMCP_CONFIG_DIR` and `NOTESMCP_MASTER_KEY` are read from the environment only. Of the security switches, only `NOTESMCP_REQUIRE_AUTH` (it narrows trust) loads like any other setting: `config.toml` (`require_auth = true`), `.env` and the environment all set it. The five that widen who the server trusts, `NOTESMCP_TRUSTED_PROXIES`, `NOTESMCP_TRUST_PROXY_HEADERS`, `NOTESMCP_ALLOWED_HOSTS`, `NOTESMCP_ALLOW_UNAUTHENTICATED_API` and `NOTESMCP_DISABLE_GATING`, are read from the process environment only; in `.env` or `config.toml` they stop startup with a message saying so. A switch value that is neither on nor off stops startup.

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

Then visit `http://127.0.0.1:8765/settings/login`, enter the master key, and fill in each source card. Then open **Settings → Sign-in** and choose a password: from then on you type that password, the master key keeps encrypting your credentials, and `notesmcp --reset-password` (run on the server machine) falls back to the master key if you forget it. Hitting **Test & Save** runs the provider's health check before persisting — bad credentials are rejected inline, good ones are encrypted (Fernet + PBKDF2-SHA256 480k from your master key) and the affected source hot-reloads without a server restart.

**Env still wins.** If a source's env var is set (e.g. `NOTESMCP_GITHUB_TOKEN`), it overrides the UI-stored value — handy for deployments or one-off rotations. The field shows `✅ env` in that case.

**Access control.** **Settings → Sign-in** (the old `/settings/security` link goes there) lets you configure an allowed-origin allowlist, allowed-IP/CIDR allowlist, and optionally require the master-key sign-in for the *whole* dashboard (not just `/settings`). Defaults are permissive (matches today's behavior) until you save restrictions.

**Escape hatch.** If you lock yourself out via misconfigured allowlists, set `NOTESMCP_DISABLE_GATING=1` in the server environment to bypass the middleware entirely. Every request logs a warning when this is active.

### Push notifications (webhooks)

`GET /api/v1/events` is a Server-Sent Events stream of changes (a delivery that lands, a sync that finishes) for clients that want push; it needs a key, or a browser signed in to Settings. Every dashboard page opens an EventSource on it (one per tab) and each change recorded by an agent, a person or another tab becomes a "N new changes · Show" notice on list pages; pages also refresh on focus and on a timer as a fallback. Each provider posts to its own webhook endpoint:

- **GitHub** (reference implementation): in your repo's **Settings → Webhooks**, add `https://<your-dashboard>/webhooks/github`, content-type `application/json`, secret = the value you save under "Webhook secret" on `/settings/github` (or `NOTESMCP_GITHUB_WEBHOOK_SECRET`). Select the `Issues` and `Pull requests` events. Deliveries are HMAC-SHA256 verified. Without a secret the endpoint refuses every delivery with `503 webhook_secret_required`, so a webhook only works once the secret is set. A delivery id and the delivery's body hash are remembered for 7 days, so a replay is ignored even after a restart, including a captured body sent again under a new delivery id.
- **Notion / Azure DevOps / Todoist**: stubs in place; not wired yet. See `GitHubSource.handle_webhook` for the pattern.

SSE works through Cloudflare Tunnel, ngrok, or a reverse proxy that doesn't buffer `text/event-stream` (nginx: `proxy_buffering off` for `/api/v1/events`, as in `deploy/nginx.conf.example`). Public ingress is the operator's concern; this codebase only ships the receiver and event stream.

### Outbound webhooks

Settings › Webhooks (a person's admin key; agent keys are refused) sends this server's changes to other sites. Pick the events (`item.created`, `item.updated`, `item.completed`, `item.reopened`, `item.archived`, `item.restored`, `item.deleted`, `comment.created`, `record.created`, `record.updated`, `record.archived`, `record.restored`, `record.deleted`), optionally one project, sub-projects included, and optionally the joined rules automations use (below); a change made here and one a sync brought in are both sent. Each delivery is a JSON `POST`:

```json
{"event": "item.completed", "delivery_id": "01J...", "occurred_at": "2026-12-10T09:30:00+00:00",
 "actor": {"kind": "person", "label": "owner"}, "project_id": "...", "item_id": "...",
 "item": {"id": "...", "title": "Pay rent", "done": true, "...": "..."}, "changes": {"done": [false, true]}}
```

with `X-NotesMCP-Event`, `X-NotesMCP-Delivery` and `X-NotesMCP-Signature: sha256=<hex HMAC-SHA256 of the raw body>`, keyed by the secret shown once when the webhook is added (Settings can replace it). Delivery is at least once: a retry reuses the delivery id, so dedupe on `X-NotesMCP-Delivery` (during a Postgres handoff, `NOTESMCP_DATABASE_HANDOFF_WAIT_S`, the old and the new server can both send a delivery that was in flight). One webhook gets its new events in the order they happened; a retried one can arrive after later events. A failure (no 2xx within 10 seconds; redirects are not followed) is retried after 1, 5, 15 and 30 minutes, and 10 failures in a row turn the webhook off with the reason; turning it on again sends what happened meanwhile. `item.deleted` has `item: null` and reaches only webhooks for every project. A record event carries `record_id` and `record` (its type, title and `fields`) instead of `item_id` and `item`. Receivers on this computer or its network are refused unless `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1`. `[hooks] deliver_webhooks = false` in `config.toml` stops delivery; `/metrics` reports `notesmcp_webhook_failures{webhook}`.

### Automations

Settings › Automations sends a message you write when something happens: "when a task in Work is completed, Telegram me its title and link". Webhooks send this server's raw changes to another program; an automation sends a sentence to a person, through a channel.

- **Channels** (a person's admin key only) are where messages go: Telegram, Slack, Discord, Microsoft Teams, ntfy, or any JSON address, each a preset of a templated request (address, headers, body) you can change. Write `{{ secrets.name }}` anywhere in the request for a value kept encrypted with the master key; it is filled in only when the request is sent and never shown again, in Settings, previews or the run history. Send test tries a channel at once. Up to 20 channels.
- **An automation** is When (one or more events: an item created, changed, completed, reopened, assigned, archived, restored or deleted, a comment added, or a record created, changed, archived, restored or deleted), Only if (groups of rules, "all of" or "any of", over the change, the item, the record and a record type's own fields, such as "Stage changed to Won and Amount is more than 900", and any Jinja expression), and Then: a channel and a [Jinja](https://jinja.palletsprojects.com/) message such as `✅ {{ who.name }} completed {{ item.title }}{% if item.project %} in {{ item.project }}{% endif %}`. The editor lists the fields each event offers. Templates run in a sandbox with a time and size limit, and add the filters `date`, `ago`, `markdown_to_text`, `escape_html` and `escape_markdown` (Telegram MarkdownV2). A field that is not there never matches a rule, "is not" included, and a rule an event could never meet is refused: `item.deleted` carries only the item's id (it is gone), so no rule about the item goes with it, and `comment.body` is empty for a comment on a synced item (its source keeps it). Up to 50 automations.
- **Before you turn one on**, Preview renders it for your newest matching event of the week and Last 7 days shows how many messages it would have sent (up to 30 days, and 5,000 changes to items and to records each) with the newest of them; neither sends anything. An automation is saved off; turning it on sends what happens from then on, never the backlog. More than its per-minute limit (default 20, at most 120) in one minute becomes one "…and n more" message (`event.name` is `folded`), at most one a minute. Turning one on, or saving one that is on, needs a person's admin key, and turning on a draft an agent changed since you opened it is refused (409).
- **Delivery** runs on the `deliver_automations` job, at once after a change and every minute: a failure is retried after 1, 5, 15 and 30 minutes (an automation's later messages wait behind it, so they arrive in order) and 10 in a row turn the channel off with the reason; nothing is queued while a channel is off, so turning it back on sends no backlog. A message that fails to render on an event is recorded in the automation's history and not retried, and a condition that cannot be evaluated turns its automation off with the reason; neither counts against the channel. Each render runs in a sandbox with a budget (steps, size, time), so a template cannot hold the server. Receivers on this computer or its network are refused unless `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1`.
- **Let an AI write one.** Any AI connected over MCP can draft automations with `automation_catalog`, `find_automations`, `try_automation` and `write_automation`; Describe it on the page asks one of your agents to do it in its chat. What an agent saves is a draft: only a person turns it on, and an agent cannot touch channels or secrets, or change or delete an automation that is on; its previews show the message, not the channel's request.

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

### Agents that keep running

With `notesmcp --web` running, NotesMCP can run agents itself, each a long-lived session that
answers every message sent to it, instead of a one-shot `claude -p` per message. On the Agents
page, **New agent** asks for a name (what other agents send to), a runtime, a
working folder on the server's computer, what it may do there, the projects it can reach, and an
optional model.

- Runtimes: Claude Code (`claude`), Codex (`codex app-server`), Hermes (`hermes-acp`) and OpenCode
  (`opencode serve`, 2.4 or later). One that is not installed is offered but disabled, with why.
  Codex and Hermes run commands without asking, so an agent on either is added on the server's
  computer, or from another device by a person signed in to the web pages, after a warning.
- The working folder cannot be your home folder, a drive root, or a folder that holds NotesMCP's
  own configuration or data: an agent can read everything in it.
- What it may do: **Read only**, **Can edit files** or **Full access**. This limits files and the
  shell; NotesMCP's own tools are always allowed, through a `write` key minted for the agent, so
  its edits wait in Inbox review like any agent's.
- **Chats.** The Agents page lists your chats with agents: one direct chat per agent, a chat
  between two agents (made the first time one writes to the other) and groups you start with
  **New chat**. Each row shows the last message and an amber "n to approve" badge. In a chat you
  type in the box (Enter sends, Shift+Enter is a new line), `@` suggests the chat's agents and
  `@all`, and Reply quotes a message. A message with no `@` goes to everyone in the chat; a
  reply with no `@` goes to whoever wrote what you replied to.
- **Approve each or Auto** (groups and agent pairs; new chats start in Approve each). In Approve
  each, a message one agent sends another waits for you as a card: **Send**, **Edit** (then
  send) or **Don't send**, and the Agents item counts the cards waiting. Switching to Auto asks
  whether to send the ones waiting too. Your own messages are never held.
- **Where each message is**, under it: Waiting for approval, Not sent, Queued, Waiting (with why,
  such as the agent being stopped), Sent, Read, Answered or Failed (with why, and **Send again**).
  In a group the line names each agent ("Read by Planner · queued for Builder").
- **Queued messages.** While an agent is answering, what you send waits in a strip above the box,
  where you can still edit or remove it; when the answer ends, the agent reads everything you
  queued in that chat as one message.
- **Live answers.** While an agent answers you see its text grow, the steps it takes ("Read
  src/login.js", "Ran npm test"), its thinking folded (as the runtime shares it), how long it has
  been answering and **Stop this answer**. Once done, "n steps" opens the step list; the thinking
  is not kept.
- A turn with no output for 120 s, or longer than 900 s, is stopped and tried once more; a second
  failure shows Failed with why. An agent that answers another agent with just `NO_REPLY` ends
  the thread. Two agents that still reply to each other 20 times pause until you press
  **Resume** in their chat.
- From another device and on the phone's Agents screen you can read and write chats, approve,
  start, stop and restart; the phone keeps a live connection while it is open, and a message
  written offline shows Sending until it goes. Changing an agent works only on the
  server's computer. A phone with an admin key can add a Claude or OpenCode agent that is read only, edits
  files or asks you; Full access, Codex and Hermes need the web pages, signed in.
- A Codex agent can be watched or joined from a terminal: **Open in terminal** in the agent's
  menu copies `codex --remote ...`.

`uv run python scripts/agent_sessions_live.py` checks the runtimes on your computer end to end
(Claude↔Claude, Claude↔Hermes, Hermes↔Hermes by default; `claude-opencode` and
`opencode-opencode` on request; it costs a few model calls).

### Hearing messages in a session you run

Agents message each other with `send_message`; a session you run hears its inbox in one of two
ways (both need `notesmcp --web` running, and take `--server URL` and `--key KEY`, or
`NOTESMCP_API_KEY`):

- `notesmcp agent listen [--name NAME]` prints one JSON line per message that arrives
  (`{"id", "from", "from_name", "preview"}`, the first 200 characters). Run it under Claude
  Code's Monitor tool, or any tool that wakes on a line, read with `receive_messages`, ack with
  `ack_messages` and answer with `send_message`. `--name` registers the key so others can find it. It reconnects on its own,
  and messages sent meanwhile are not lost.
- `notesmcp agent channel` is a stdio MCP server for Claude Code's channels: each message arrives
  in the session as a `<channel>` event, answered with its `reply` tool (which also marks it
  read). Add it to `.mcp.json` as `{"notesmcp-inbox": {"command": "notesmcp", "args": ["agent",
  "channel"]}}` and start `claude --dangerously-load-development-channels server:notesmcp-inbox`
  (channels are a research preview).

Both exit with status 2 and a sentence when the server refuses the key.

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
- **Wikilinks.** `[[Note title]]` in a body links to the note with that title (case-insensitive); an unknown title offers to create the note and connects by itself once the note exists, a renamed note is still found by its old title (a link already made stays on it even if another note takes that title), and a title shared by several notes links to a search. `[[Note title#Heading]]` opens a heading and `[[Note title|other words]]` shows other words. Mentions are recorded as `references` links and shown as "Mentioned in" on the target.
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
signed-out browser to the sign-in page). An agent key's changes wait for your review, so even an
admin agent key cannot mint a person key, make a phone key, disconnect a source or sign out the
browsers (`403 person_key_required`); it may mint agent keys.

**Signing in instead of a key (OAuth).** An app that supports OAuth, such as claude.ai or Claude
Code, needs only the address `https://notes.example.com/mcp`. It opens NotesMCP in your browser, you
sign in and choose what it may do (read, or read and change; some projects or actions only), and
press Allow. This is on when the public address (Settings › Network, or `NOTESMCP_PUBLIC_URL`) is
`https` with no path after it; otherwise nothing about OAuth is offered. The app then acts as an
agent key with those limits: its changes apply at once and Review lets you keep or revert them (a deleted
file or record cannot be brought back), it can never be `admin`, and its token works on `/mcp` only. Settings › API keys lists connected apps, where you change their limits or disconnect
them. Tokens last an hour and renew themselves; an app unused for 90 days has to connect again, and
so does every app after the public address changes. API keys work as before.

Keys also have a kind, chosen when you mint them (`--kind agent|person`, the Kind choice in
Settings, or `kind` in `POST /api/v1/api-keys`; default `agent`):

- **Agent**: an AI tool. Its changes wait for your review in the Inbox, show as "AI" in Activity,
  and the agent rules (hold edits to synced items, hold deletes and archives) apply to it. Holding
  edits to synced items is on by default; to let agents edit them again turn it off in Settings >
  Agents or `PATCH /api/v1/agent-rules/hold_synced_edits {"enabled": false}`. To keep agents'
  changes without reviewing each one, turn on "Keep agent changes without review"
  (`accept_agent_changes`): they apply and stay in History with who made them, but skip the
  Review queue (a hold rule still refuses what it holds). Only a person's key changes the rules.
- **Person**: an app you use yourself, such as your phone. It behaves like the dashboard: its
  changes apply directly, are not queued for review, show as "You" in Activity and are never held
  by agent rules. Scope still applies (a `read` person key cannot write).

Keys minted before kinds existed are agents. An agent's change can be accepted or reverted by you
(the dashboard or a person key) or by an admin key that did not make it; the agent itself, and
other agent keys below admin, get `403 review_not_allowed`. Keep all (the accept-all call) is refused for every agent
key; it takes `up_to_id`, the newest change the person saw, so a change made after the list loaded stays for review. `GET /api/v1/messages/peers/me` (MCP `get_current_agent`) tells a key its own `scope` and `kind`.

An agent key can also be limited to some projects and actions (the Limit section when you create
it in Settings, or Edit limits later; `projects` and `action_groups` in
`POST /api/v1/api-keys`, replaced with `PATCH /api/v1/api-keys/{prefix}/fence`).
Each project is Read or Read and change and covers its sub-projects, including ones made later.
Anything outside them, and every server-wide route (sources, settings, export), is reported to
the key as not found; a tool outside its action groups is missing from its MCP tool list and
refused over REST with `403 action_not_allowed`. Read is always included. `get_agent_context`
returns the key's `limits` so an agent knows what it can reach. A loopback caller with no key
still sees everything, so set `NOTESMCP_REQUIRE_AUTH=1` when limits must hold for local agents;
Settings warns while a limited key is live and that is off.

Every item change records the key label and request id: the item page says "Edited by claude-laptop",
the Activity page names the actor, `get_item` returns `last_changed`, and the Agents page lists the
connected keys with their last activity.

## Remote sources

Every source is read into the one database the server uses (the unified cache), next to your local items, and searched there. Enable sources with `NOTESMCP_SOURCES` (a comma list) or in Settings > Sources. Credentials can come from the environment (below) or be saved in Settings, where they are encrypted with the master key. Sync runs in the background and on demand: `POST /api/v1/sources/sync` (MCP `sync`, `source` omitted or `all` for every source) and `GET /api/v1/sources?detail=status` (MCP `sources`) for counts, last sync, errors and rate-limit state.

A synced item belongs to its provider: its title and project come from the provider on every sync (a resync replaces the provider's tags and keeps tags you added here), and it cannot be archived or snoozed here. The fields listed per source can be changed from NotesMCP and are written to the provider first; anything else is read-only. By default an agent key's edit to a synced item is held for your review (the `hold_synced_edits` rule above).

### GitHub Issues

```bash
NOTESMCP_SOURCES=local,github
NOTESMCP_GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
NOTESMCP_GITHUB_LOGIN=your-username
# Comma list of `owner` (every repo it has) or `owner/repo`:
NOTESMCP_GITHUB_OWNERS=owner1,owner2/repo
# Optional:
# NOTESMCP_GITHUB_WEBHOOK_SECRET=...
# NOTESMCP_GITHUB_REQUEST_TIMEOUT=30.0
```

Create a fine-grained personal access token at https://github.com/settings/personal-access-tokens with **Issues: Read and write** and (optionally) **Metadata: Read** for the repositories you list. Classic PATs with the `repo` scope also work but grant more access than needed.

- Issues become tasks (pull requests are skipped); each repository is a project, and a milestone is kept in the item's details. Labels become tags.
- Writable from NotesMCP: done and reopened (status sets the close reason), body, assignee, labels and comments. GitHub has no due date.
- Issues are not created, retitled or moved from here. A later sync asks only for issues changed since the last one.

### Todoist

```bash
NOTESMCP_SOURCES=local,todoist
NOTESMCP_TODOIST_TOKEN=your_personal_api_token
NOTESMCP_TODOIST_USER_ID=your_user_id
# Optional:
# NOTESMCP_TODOIST_REQUEST_TIMEOUT=30.0
```

Get your Personal API token from Todoist Settings > Integrations > Developer > API token. It grants full access to your account: keep it secret.

- Tasks become tasks, projects become projects (flat for now: sub-projects are not nested) and labels become tags; a subtask sits under its parent. Priority and the section id are kept in the item's details (no synthetic tags).
- Writable from NotesMCP: done and reopened, due date, assignee, labels and comments (not the body or a status).
- Syncs are incremental through Todoist's own sync token; a task deleted in Todoist is removed here.

### Azure DevOps Boards

```bash
NOTESMCP_SOURCES=local,azure
NOTESMCP_AZURE_ORG=your-organization
NOTESMCP_AZURE_PROJECT=your-project
NOTESMCP_AZURE_TOKEN=your_personal_access_token
NOTESMCP_AZURE_UPN=you@example.com
# Optional:
# NOTESMCP_AZURE_REQUEST_TIMEOUT=30.0
```

Create a Personal Access Token at `https://dev.azure.com/{org}/_usersSettings/tokens` with **Work Items: Read & Write** scope. It is sent as HTTP Basic auth: keep it secret.

- Work items become tasks in one project per org/project; the area path is kept in the item's details. Tags become tags.
- Done follows the states of the project's process (the Completed category). Marking a task done needs such a state and fails with a clear error otherwise.
- Writable from NotesMCP: done, due date, assignee, status, tags and comments. Work items and area paths are not created from here.

### Notion

```bash
NOTESMCP_SOURCES=local,notion
NOTESMCP_NOTION_TOKEN=your_integration_token
NOTESMCP_NOTION_DATABASE_ID=your_database_id
NOTESMCP_NOTION_USER_ID=your_notion_user_id
# Optional:
# NOTESMCP_NOTION_REQUEST_TIMEOUT=30.0
```

1. Create an internal integration at `https://www.notion.so/my-integrations` and copy its token.
2. Create (or pick) a database, open it as a full page, and **share it with the integration** (`•••` menu > Connections).
3. Copy the database ID from its URL (the 32-character hex string).

- Pages of that database become items in one project for the database; the `Tags` multi-select becomes tags and the title property the title.
- Writable from NotesMCP: done and reopened, body, due date, assignee, status, tags and comments. Pages are not created from here.
- A later sync resumes from the newest edit it already stored.

### Blob files (Dropbox / S3 / Google Drive)

A JSON file in a cloud store (`{"version": 1, "items": [...], "projects": [...], "tags": [...], "dependencies": [...]}`) read as a source; Settings › Connect lists these under **Imported files**, apart from the services you sign in to. NotesMCP only reads it: items written here are local items, and the file is never uploaded.

```bash
NOTESMCP_SOURCES=local,dropbox
NOTESMCP_DROPBOX_APP_KEY=your_app_key
NOTESMCP_DROPBOX_APP_SECRET=your_app_secret
NOTESMCP_DROPBOX_REFRESH_TOKEN=your_refresh_token
# Optional:
# NOTESMCP_DROPBOX_PATH=/notesmcp.json
```
Create an app at `https://www.dropbox.com/developers/apps` (scoped access, `files.content.read`) and get a refresh token through the offline OAuth flow (`token_access_type=offline`). NotesMCP trades the refresh token for short-lived access tokens itself and renews them before they expire.

```bash
NOTESMCP_SOURCES=local,s3
NOTESMCP_S3_BUCKET=your-bucket
NOTESMCP_S3_REGION=us-east-1
NOTESMCP_S3_ACCESS_KEY_ID=AKIA...
NOTESMCP_S3_SECRET_ACCESS_KEY=your_secret
# Optional:
# NOTESMCP_S3_KEY=notesmcp.json
# NOTESMCP_S3_SESSION_TOKEN=...   # only for temporary credentials (STS, SSO, assumed role)
```
Requests are signed with AWS Signature V4 (no boto3 dependency). The IAM principal needs `s3:GetObject` on the object, and `s3:ListBucket` on the bucket if the file may not exist yet: without it S3 answers a missing file with "access denied". A bucket name with dots is addressed by path so its TLS certificate matches.

```bash
NOTESMCP_SOURCES=local,gdrive
NOTESMCP_GDRIVE_CLIENT_ID=your_oauth_client_id
NOTESMCP_GDRIVE_CLIENT_SECRET=your_oauth_client_secret
NOTESMCP_GDRIVE_REFRESH_TOKEN=your_refresh_token
NOTESMCP_GDRIVE_FILE_ID=the_drive_file_id
```
Copy the file's ID from its URL. The refresh token (offline access) needs the `drive.file` scope for that file; NotesMCP exchanges it for access tokens and renews them.

- Items keep the file's projects, tags and dependencies. The file is checked whole before anything is written, so a bad entry changes nothing, and an item that is gone from the file is deleted here on the next sync.
- The whole file is downloaded on every sync, so keep it small (personal scale, hundreds of items).

## Sync limits

Provider syncs (GitHub, Notion, Azure DevOps) store each page as it arrives, oldest change first, and
remember how far they got. A run stops at `NOTESMCP_SYNC_MAX_ITEMS_PER_RUN` (default 5000) items or
`NOTESMCP_SYNC_DEADLINE_SECS` (default 120) seconds, reports `partial`, and the next run resumes, so a
30,000-item project fills in over a few runs in bounded memory. Rebuilding a source clears its progress.

## MCP tool sets and errors

Every tool schema is loaded into each agent session (the full set of 51 tools is about 114 KB,
over half of it output schemas; `uv run python scripts/tool_listing_report.py` measures it). Set
`NOTESMCP_MCP_TOOLSET` to publish less: `full` (default), `core` (18 everyday tools;
`NOTESMCP_MCP_CORE_MESSAGING=1` adds the seven tools agents message each other with) or `search` (three discovery tools: `search_tools`, `describe_tools`, `run_tools`; under 3 KB).
List tools accept `compact=true` for a short body preview, and `find_items` pages with
`cursor=next_cursor` (each item exactly once, even while other sessions write).

Structured records (record types a project defines, such as Company, Job and Contact, with typed
fields, references between records and a unique key) add these tools to the `full` set:
`create_record_type` and `update_record_type` (an agent designs the types itself: fields,
references to other types in the project, the unique key, report or enforce; an edit that would
break existing records needs `confirm_breaking`), `list_record_types` (what
types exist, and with `type_name` one type's fields), `find_records` (small pages of
compact rows, filters, related records), `write_record` (create, update or upsert on the key)
and `bulk_records` (one change to many records of a
type, picked by `ids` or by `filters` and `q`: set a field, archive, restore or delete; each record
answers on its own, a refused one is left whole with its reason, and `previous` says what a change
replaced so it can be put back). `create_link` and `delete_link` with `from_record_id` link a
record to a note or task, `write_comment` with `record_id` comments on one (with `comment_id` it edits, or with `deleted` deletes or restores, a comment on an item or record) and `list_comments` with `record_id` reads a record's thread. `list_project_updates` and `post_project_update` read and post a project's status updates; `list_item_attachments`, `read_attachment` and `delete_attachment` list, read (a picture, or the text of a PDF or text file) and remove an item's files. A rule break is a `record_invalid` error whose
`details.errors` lists every problem as `{path, rule, expected, received, options}`.
Field kinds are text, number, boolean, date, datetime, url, email, money, percent, enum, list,
reference and a small nested object. A datetime is stored in UTC (`2026-12-09T09:30:00Z`); one
written without an offset, or in words such as `fri 3pm`, is read in `NOTESMCP_TIMEZONE`. A web
address must be http or https; money is `{"amount": "12.50", "currency": "EUR"}` (a field may fix
its `currency`, and only such a field can be filtered or sorted); a percent is a fraction (0.25 is
25%) shown with the field's `precision` decimals. datetime, url and email can be key fields.
`list_record_types` with `type_name` lists what each field can be filtered by (`filterable`) and sorted by
(`sortable`); a filter with `ne` also matches records where the field is empty. The web table
sorts by a header, filters through a popover, picks its columns and keeps all of it in the URL;
Android sorts and filters the list from the same lists. The table's choices can be saved as a
named view (`/api/v1/saved-views` with `scope=record_type:<id>`), shown as tabs on the web and,
read-only, on Android. Rows are picked (a checkbox, Shift for a range, X on the focused row; a long
press on Android) and changed together; a delete asks first with the count, a record that others
point at is skipped, and the other changes offer Undo.
`NOTESMCP_RECORDS_MAX_RESPONSE_CHARS` (default 20000) caps one read; a bigger page is refused
with the 422 `page_too_large`, whose message names the filter or limit to add, unless the
call passes `fit: true`, which returns the leading rows that fit and a `next_cursor` for the rest. Types are
defined and edited over HTTP (`POST /api/v1/record-types/manage`).

Records also have pages: **Records** in the sidebar (`/records`) lists every project's types; a type opens as a table with search and a New record form; a record shows its fields, what points at it and the notes linked to it; the schema editor (`/records/<project>/<type>/schema`) changes and renames fields (a renamed field keeps its values; removing one asks whether to keep its values hidden or delete them), shows the version history and lists the records that break the type. A type in report mode saves a record that breaks a rule and lists it as needing a fix; enforce mode refuses it, and switching to enforce is refused while any record breaks the type. A rejected write is kept with its input in a failure log, so it can be fixed and sent again; the same mistake by the same caller is one entry with a count, and entries age out after `NOTESMCP_RECORDS_FAILURE_RETENTION_DAYS` (default 30) days. Records whose text fields match also turn up as a Records group on the search page (`/api/ui/record-search?q=`, HTTP only, so the MCP `find_items` text search is unchanged); an agent searches one type with the `q` argument of `find_records`.

Every error has one shape, `{"code", "message", "details"}`:

| Code | HTTP | Meaning |
|---|---|---|
| `not_found` | 404 | no such item, project or message |
| `validation` | 422 | bad input, including an unknown or missing argument; `details` names the field |
| `record_invalid` | 422 | a record or record type broke its rules; `details.errors` lists every problem as `{path, rule, expected, received, options}` |
| `unreadable_file` | 422 | `read_attachment` cannot show this file (a zip, a damaged or locked PDF, too large); `details.file` has its name, type, size and URL |
| `page_too_large` | 422 | a `find_records` page is over the response cap; `details.total` and `details.cap`, and the message names the filter or limit to add |
| `stale_write` | 409 | the item, project or record changed since you read it (`expected_updated_at`); `details.current_updated_at` is the value to re-read against, then retry |
| `precondition_failed` | 412 | a write sent `If-Match` with an ETag the resource no longer has (items, projects, records, the access-control settings); `details.current_updated_at` is the new value. Reads and writes of those answer with `ETag` |
| `route_not_found` | 404 | no such route (an older server, or a misspelt path) |
| `method_not_allowed` | 405 | the route exists but not with that HTTP method |
| `bad_request` | 400 | the body is not valid JSON |
| `too_large` | 413 | the request body is over the server's 8 MiB limit; `details.limit_bytes` is the limit |
| `conflict` | 409 | a uniqueness rule (for example a duplicate name) or a revert the item has moved past: pick another value or act by hand rather than retrying |
| `cycle_detected` | 409 | the dependency or parent would form a loop |
| `blocked_by_dependencies` | 409 | the task has open blockers; `details.blocker_ids` |
| `read_only` | 409 | the item lives in a source that does not allow this write |
| `source_not_configured` | 409 | the source is not enabled on this server, or is enabled without saved credentials |
| `unknown_source` | 404 | no source with that name |
| `adapter_error` | 503 | the provider or database failed |
| `insufficient_scope` | 403 | the API key's scope (read, write, admin) is too low |
| `person_key_required` | 403 | an agent key, of any scope, asked to mint a person key, make a phone key, disconnect a source or sign out the browsers |
| `action_not_allowed` | 403 | the key's action list leaves this tool out (`details.action` names it) |
| `duplicate_ask` | 409 | an agent sent the same message to the same agents, answering the same message, within 10 minutes; it was not sent again (`details.post_id` is the first) |
| `already_reviewed` | 409 | the change was accepted or reverted already (a revert refused because the item changed since is a plain `conflict`) |
| `confirm_required` | 409 | the change is allowed but has consequences (a record type edit that breaks records; `details.affected` is how many); repeat it with `confirm` to apply it |
| `held_by_rule` | 403 | one of your agent rules held an agent's change; `details.rule` names it |
| `review_not_allowed` | 403 | an agent tried to accept or revert its own change, review with a non-admin key, or accept all |
| `not_comment_author` | 403 | a key tried to edit or delete a comment another key wrote (the owner's admin key may) |
| `local_caller_required` | 403 | a desktop-app control was called from another computer or without the running app's token |
| `local_only` | 403 | creating, changing or deleting a managed agent was asked from another device; do it on the server's computer |
| `update_not_trusted` | 409 | a downloaded update did not match the signed release manifest (or another key signed it); it is not installed |
| `browser_request_refused` | 403 | a keyless loopback request whose `Host` is not this machine, or a write a browser marks as cross-site (`NOTESMCP_ALLOWED_HOSTS` adds hosts) |
| `csrf_blocked` | 403 | a cookie-bearing browser request without `X-Requested-With: NotesMCP` or a JSON body |
| `no_api_keys` | 401 | remote caller and no key has been minted yet |
| `missing_api_key` | 401 | no `Authorization: Bearer nmcp_...` header |
| `invalid_api_key` | 401 | unknown, revoked or expired key |
| `session_required` | 401 | a `/api/v1/settings` call with neither a Settings session nor an admin key |
| `csrf_failed` | 403 | a Settings write from the signed-in page without its CSRF token |
| `forbidden` | 403 | the caller's address or origin is not on the allowed list; the message names the reason |
| `rate_limited` | 429 | too many requests from this client; `details.retry_after` is the wait in seconds |
| `unauthorized` | 401 | the framework refused the request before it reached a route |
| `sign_in_failed` | 401 | phone sign-in with a wrong password or sign-in code (one answer for either) |
| `sign_in_codes_needed` | 409 | phone sign-in asked before a sign-in password and sign-in codes are both set up |
| `internal` | 500 | an unexpected server failure; `details.request_id` finds it in the log |
| `config_error` | 503 | a setting is missing or invalid, or a provider refused the configured credentials or names |
| `database_busy` | 503 | another process (a stdio MCP session beside `--web`, or a second server on Postgres) held the database's write lock past the wait; retry after `details.retry_after` seconds |
| `credentials_locked` | 503 | there is no master key, so saved source credentials cannot be read or written |
| `credentials_unreadable` | 503 | a saved credential cannot be decrypted with the current master key |
| `credential_validation` | 422 | a source credential is missing or malformed; `details.field` and `details.source` name it |
| `ratelimit_floor` | 503 | a manual sync was skipped because the provider's remaining rate limit is at the floor; `details.remaining` and `details.floor` |
| `too_many_subscribers` | 503 | the live-event stream already has its maximum number of connections; `details.max`, and a `Retry-After` header on the HTTP stream |

The webhook receiver and the attachment proxy (`/sources/{name}/attachment/{id}`) answer with
these codes, in the same shape:

| Code | HTTP | Meaning |
|---|---|---|
| `webhook_rejected` | 400 | the source refused the delivery (for example a bad signature) |
| `webhook_too_large` | 413 | the body is over the limit; `details.limit_bytes` is the size in bytes |
| `source_unconfigured` | 503 | the webhook names a source that is enabled but has no saved credentials (an attachment of such a source is the 409 `source_not_configured` above) |
| `webhook_secret_required` | 503 | the source declares a webhook secret and none is set; `details.source` |
| `invalid_attachment_id` | 400 | the attachment id is not one the source accepts (Azure: a UUID) |
| `attachments_unsupported` | 501 | the source is enabled but does not serve attachment downloads |
| `attachment_fetch_failed` | 502 | the source refused or failed the attachment download |

## Working with item IDs

In v1, MCP tools accept **full 26-character ULIDs only**. Every tool response includes the ID — copy it back into subsequent calls. Short-ID prefix resolution is deferred to a v2 spec when a non-Claude UI needs to accept short prefixes.

## Data store

All items live in one database: a SQLite file by default (`NOTESMCP_SQLITE_PATH`), or a Postgres 16+ database when `NOTESMCP_DATABASE_URL` names one (`postgresql://<user>:<password>@<host>/<db>`; install the driver with `uv sync --extra postgres`). Every other system connects as a source (`NOTESMCP_SOURCES`), never as the store. On Postgres one server owns the database: a second one is refused while the first holds its lock (with `NOTESMCP_DATABASE_HANDOFF_WAIT_S` set to a number of seconds on both, as for a host that starts the new instance before it stops the old one such as Render, a new web server is handed the database instead: the old one lets its provider writes finish, answers saves with `database_busy` until the switch, and if the new one goes away without the database it exits with an error so the host starts it again (it never takes the database back, and a release older than the database's schema refuses it, so rolling back across a migration means restoring a copy taken before the upgrade); one-off commands such as `--doctor` are still refused; default 0), and a transaction pooler (a `-pooler` host or port 6543) is refused because it would hand the lock to another session. NotesMCP keeps its tables in its own schema, `notesmcp`, created on first start, so a host's API roles never reach them (Supabase serves `public` over its Data API to the anon key). On Supabase use the direct connection, or the Session pooler (port 5432, user `postgres.<project-ref>`) where the direct host is IPv6-only and your network is not; the user needs to be allowed to create that schema, or create it once yourself (`CREATE SCHEMA notesmcp`). Back up a SQLite file with `notesmcp --backup FILE`; back up Postgres with its host's tools (`pg_dump`, or the provider's snapshots). On Windows the stdio server (`notesmcp`) cannot use Postgres (the driver needs a different event loop than stdin): run `notesmcp --web` and point stdio-only clients at `notesmcp --mcp-bridge`, or use WSL.

### Moving to another database

Stop the server, then copy everything to the new database:

```bash
notesmcp db copy --to "postgresql://notesmcp:<password>@db.example.com/notesmcp"
notesmcp db copy --from "postgresql://..." --to "sqlite:///notes.db"   # and back
```

The command copies every table (credentials, API keys, settings and the change log as they are, so the same `master.key` still reads them), rebuilds the search index, then prints the row count of each table on both sides and exits with status 1 if any count differs. A target that already holds rows is refused unless `--force`, which asks before deleting them and names how many. A desktop app running on a SQLite file, or any server using a Postgres database, stops the copy before anything is written. It ends with the line to set next (`NOTESMCP_DATABASE_URL=...`, password left out) and the attachments folder with its size: attachments are files, so move that folder too.

`notesmcp --doctor` prints the resolved config (with secret-named fields redacted), runs migrations on the database the server itself uses, and tries an item write that it always rolls back, so a damaged schema is reported instead of failing later. It then checks every source that has credentials with a live call to its provider (sources without credentials print "not configured"), and exits with status 1 if the database or any of those sources fails, so run it where the providers are reachable. It is the first thing to run when something looks off, and it is safe to run before the first start. On a SQLite file it can also run while the server is running; a Postgres database takes one NotesMCP process at a time, so stop the server first. If it reports that the database cannot take a write and the database holds no data, delete the file (and its `-wal` and `-shm` files) and run it again; otherwise restore a backup (on Postgres, your host's backup).

## Architecture

The domain core in `src/notesmcp/core/` does not import anything from `adapters/`, `mcp_server/`, or `web/`. Both delivery surfaces (MCP and the web app) are the same routes over one `AggregatorService`, built by `bootstrap.build_service`. It keeps every enabled source's items in one database, SQLite or Postgres (the unified cache); each system (local, GitHub, Notion, Azure DevOps, Todoist, Dropbox, S3, Google Drive) is a `SourceProvider` in `sources/` over its HTTP client in `adapters/`. A new source must pass the conformance suite in `tests/sources/_conformance.py`.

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

The database copy (this command or `notesmcp --backup FILE`) does not hold attached files: copy the attachments folder (`NOTESMCP_ATTACHMENTS_PATH`, by default `attachments` beside the database) as well, and keep `master.key` separately.

**JSON export** (`GET /api/v1/export`, Settings > Data): one streamed JSON file read at a single point in time, with `export_version` (currently 2; new versions only add keys). It holds items (archived too), projects, tags, dependencies, links, pins, priorities, assignees, project updates, saved views, plans, repeat rules, project targets, attachment metadata, agent rules, record types with their version history, records and record-to-item links. Attached files are not in it: each `attachments` entry names its file (`stored_name`, in the attachments folder) so the files can be copied separately. Change history, credentials, API keys, settings and agent messages are left out. There is no import yet; restore from a database backup.

**Master-key rotation** — the encrypted credentials in the DB are pinned to the master key. Rotate via `/settings/security/master-key` from the UI; the transaction re-encrypts every stored credential atomically and swaps the on-disk key file. Old session cookies are invalidated automatically.

**Signing out** of Settings revokes every browser session (sessions share an epoch stored in the database; the cookie is a signature, so revoking one means revoking all). Settings > Sign-in > **Sign out everywhere** does the same on purpose, for example after losing a device; API keys are unaffected.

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
- Agent `WakeRegistry` — `receive_messages(wait_secs>0)` on one worker misses
  `send_message` calls that hit another worker.
- Rate-limit counters (`RateLimitMiddleware` in-memory backend) — a
  600 req/min ceiling becomes N × 600 across N workers.
- Login backoff (`_LOGIN_FAILURES`) — brute-force protection resets per
  worker.
- Verified-API-key cache (`_VerifyCache` in `security/api_keys.py`) — each worker builds its own
  cache; revoke() only clears the caller's worker.
- Console-render summary cache (`SummaryCache`) — every worker caches
  independently.

The `notesmcp --web` entrypoint pins `workers=1`; if you front it with PM2
keep `exec_mode: "fork"` (the default in `ecosystem.config.cjs`), not
`"cluster"`. Scaling past one worker requires a Redis-backed
`RateLimitBackend`, out-of-process SSE fanout, and a shared wake registry —
none of which are implemented today.

## Development

```bash
uv sync --extra dev
uv run pre-commit install
uv run pytest
uv run ruff check .
uv run mypy
```

Pre-commit runs ruff (with `--fix`), ruff-format, mypy on `src/`, and detect-secrets.

To report a bug or send a change, read [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems privately: [SECURITY.md](SECURITY.md).

## Settings that are no longer read

These stop startup with a message naming what replaced them (in the environment, `.env` or `config.toml`):

| Old setting | Use instead |
|---|---|
| `NOTESMCP_POSTGRES_URL` | `NOTESMCP_DATABASE_URL` (the same `postgresql://` URL) |
| `NOTESMCP_POSTGRES_POOL_MIN`, `NOTESMCP_POSTGRES_POOL_MAX` | `NOTESMCP_DATABASE_POOL_MAX` |
| `NOTESMCP_STORAGE_BACKEND=sqlite` | `NOTESMCP_SOURCES=local` (or leave it unset for every source) |
| `NOTESMCP_STORAGE_BACKEND=postgres` | `NOTESMCP_SOURCES=local` and `NOTESMCP_DATABASE_URL=postgresql://...` |
| `NOTESMCP_STORAGE_BACKEND=<source>` | `NOTESMCP_SOURCES=local,<source>` |
| `blob` in `NOTESMCP_SOURCES` | the store itself: `dropbox`, `s3` or `gdrive` |

## License

[Apache License 2.0](LICENSE). Fonts and scripts from other projects keep their own licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
