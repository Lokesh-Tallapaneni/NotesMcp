# NotesMCP for Android — product and technical specification

Status: draft 1 for review. Nothing here is built. Facts about the server (endpoints, headers, field names, design tokens, motion values) were read from this repository on 2026-11-13; anything not confirmed is marked **To verify**.

---

## 1. Summary

A lightweight native Android app that does what the NotesMCP web UI does, against the user's own NotesMCP server.

- **Thin client.** The server keeps doing the syncing (GitHub, Notion, Azure DevOps, Todoist, files), search indexing, dependency logic and the MCP surface. The app never talks to those providers.
- **Offline-first reading.** The app always reads from a local database. If there is no internet it shows what it last downloaded. If there is internet it refreshes.
- **Offline writes are limited on purpose.** While offline the user can create new things (they are queued and sent later). They cannot edit or delete existing things.
- **First launch asks for the server.** The server URL can be anything, so the first screen asks for the URL and an API key, tests the connection, and stores both securely.
- **Looks and feels like the web app.** Same colours, type, spacing, status icons, motion and responsive behaviour, translated to Android.

### Goals
1. Feel as fast and calm as the web UI, on a mid-range phone.
2. Small download (target under 10 MB installed from an AAB, see section 13).
3. Never lose something the user created offline.
4. Never show stale data as if it were fresh; always say when data is old or offline.
5. Be usable one-handed on a phone and well laid out on tablets and foldables.

### Non-goals (version 1)
- Running the aggregator or any source connector on the phone.
- Editing or deleting existing items while offline.
- Push notifications from the server (no push channel exists; see section 12).
- iOS.
- Managing several servers at once.

---

## 2. The offline rules (the contract)

This table is the rule every feature must follow. Tests in section 15 are written against it.

| State | Reading | Creating new | Editing / deleting existing |
|---|---|---|---|
| **Online** (server reachable) | Refresh from server, update local database | Sent immediately | Allowed, sent immediately |
| **Offline** (no network, or server unreachable) | Show the local database; clearly marked as "last updated …" | Allowed. Saved locally with a **Pending** badge and queued | **Not allowed.** Buttons are disabled and explain why |
| **Reconnecting** | Refresh | Queue is sent in order, then data refreshes | Allowed again |

"Existing" means anything the server already has, including things the user created earlier from this phone and that were already sent. Things still **Pending** (created offline, not yet sent) are the one exception, see 7.5.

What counts as **creating** in version 1: new task, new note, new project, new tag. Items created from the share sheet or a shortcut count as new tasks or notes.

What is deliberately online-only even though it looks like "adding": comments on an existing item, links between items, dependencies, attachments, tags added to an existing item. Reason: each of these changes an existing thing, and several have no idempotency protection on the server (section 12), so replaying them could duplicate. **Open decision D1** if you want any of these allowed offline.

---

## 3. Technology choices

Chosen for small size and native feel. Every dependency has to justify its weight.

| Concern | Choice | Why |
|---|---|---|
| Language | Kotlin | Android's first-class language; smallest runtime cost; coroutines for sync |
| UI | Jetpack Compose with **our own theme** (Compose Foundation + a small custom component set) | Material 3 would pull in a look we do not want and extra size. We style components ourselves to match the web |
| Local database | Room (SQLite) | Source of truth for every screen; supports full-text search later |
| Network | Ktor client (OkHttp engine) or Retrofit + kotlinx.serialization | Pick one; both are small. Decide in milestone 0 |
| Background work | WorkManager | Replays the queue and refreshes when the network returns, survives process death |
| Settings and secrets | DataStore for settings; Android Keystore-backed encrypted storage for the API key | Key never stored in clear |
| Images | Coil (only for attachments) | Loaded on demand |
| Dependency injection | Manual constructor injection or Koin | Hilt adds build weight; keep it simple |
| Icons | Our own vector set (the web's status icons and nav icons redrawn) | Do not ship Material Icons Extended (large) |
| Fonts | **Bundled** Inter (400, 500, 600, 700) and JetBrains Mono (400, 500) as app resources | The web loads fonts from Google; the app must work with no internet |
| Min / target SDK | Min 26 (Android 8), target latest stable | Covers essentially all active devices |
| Build | R8 full mode, resource shrinking, AAB with ABI splits, baseline profile | Size and startup |

---

## 4. Architecture

```
UI (Compose screens, our design system)
   ↕ state / events
ViewModels (one per screen; hold UI state, call repositories)
   ↕
Repositories (the only thing screens talk to)
   ├── reads  → Room DAOs (always)
   └── writes → online: API then Room  |  offline: Outbox + Room (pending rows)
Sync engine (pull per screen, reconcile into Room)
Outbox (durable queue of create actions) + OutboxWorker (WorkManager)
Connectivity monitor (network + server reachability → Online / Offline)
API client (typed calls to /api/v1, error mapping)
Secure store (server URL, API key, last-sync timestamps)
```

Rules:
- **Screens never call the network.** They observe Room through repositories. A refresh updates Room, and the screen updates by itself.
- **One direction of truth:** server → Room → UI. A local pending row is the only thing that can exist in Room without the server knowing about it.
- **Single-module app** to start (smaller, faster builds). Split into modules only if build time hurts.

Suggested packages: `ui/` (theme, components, screens), `data/local` (Room), `data/remote` (API), `data/sync`, `data/outbox`, `domain/` (models, rules such as status calculation), `core/` (connectivity, secure store, time).

---

## 5. First launch and sign-in

### 5.1 Connect screen (first launch, and after "Sign out")
Fields:
1. **Server URL** — free text. Examples shown: `https://notes.example.com`, `http://100.64.0.5:8765`.
2. **API key** — password-style field with a show/hide toggle. Placeholder `nmcp_…`.
3. **Connect** button.

Behaviour:
- Normalise the URL: trim spaces, add `https://` if no scheme, remove trailing slashes, remove a trailing `/api` or `/api/v1` if the user pasted it.
- **Test connection**, in order, showing each step with a status icon (same ring / check / diamond icons as the web):
  1. Server reachable: `GET /health` (outside `/api`, so it needs no key). **To verify** its exact response; `GET /api/v1/health` returns the database and per-source states but does require a key.
  2. Key accepted: an authenticated read, e.g. `GET /api/v1/nav/counts`. A 401 says "That key was not accepted". A 403 says what scope is missing.
  3. Key scope: the app needs at least **write** for creating; a **read**-only key means the app is view-only and must say so. `GET /api/v1/agents/whoami` returns the key's prefix and registration state, **not** its scope, so the scope has to be learned another way: a server change that includes it (see D2/D5 area, proposed in 12.4) or, until then, from the first 403 on a write.
- On success: store URL and key, download the first data set (section 7.2), then go to **Today**.
- On failure: show the reason in plain words and keep the fields filled in.

Help text under the key field: "Create a key in the NotesMCP web app under Settings → Keys. Use a key with write access." A **Scan QR code** option is proposed in section 12 (server change D5).

### 5.2 Network rules for the URL
- **HTTPS** is accepted for any host.
- **Plain HTTP** is accepted only for private addresses: `localhost`, `10.x`, `172.16–31.x`, `192.168.x`, Tailscale `100.64.0.0/10`, and `*.local`. Anything else with `http://` is refused with an explanation, with an advanced "I understand the risk" override stored per server.
- **Self-signed certificates:** not trusted by default. Version 1 shows a clear error. **Open decision D4** (let the user trust one certificate fingerprint).
- Implementation note: Android's cleartext policy is set in the network security config; the app needs `usesCleartextTraffic` enabled and enforces the private-address rule itself in the client.

### 5.3 After sign-in
- The key lives in encrypted storage. The server URL and the identity shown in Settings ("Connected to notes.example.com as key nmcp_ab12…") are not secret.
- **Sign out** clears the key, the queue (after a warning if anything is Pending), and the local database.
- **Change server** is "Sign out" then Connect. The local database is wiped so two servers' data never mix.
- **If the server returns 401 later** (key revoked or rotated): pause syncing and the queue, keep the local data readable, show a banner "Your key was rejected. Sign in again", and open Connect with the URL pre-filled. Pending creates are kept and sent after the new key is accepted.
- Optional (D3): biometric / device-credential lock when the app opens.

---

## 6. Connectivity model

Three states, shown in a small status control in the app bar and a banner when not Online:

- **Online:** network available and the last request to the server succeeded.
- **Offline:** no network, airplane mode, or the server could not be reached (timeout, DNS failure, connection refused).
- **Server error:** the server answered with 5xx repeatedly. Treated like Offline for writes, but the banner says the server is having trouble.

How it is decided:
- Android `ConnectivityManager` network callback says whether any validated network exists.
- A network is not enough: the server must answer. After a failure, the monitor marks Offline and retries `GET /health` with backoff (5 s, 15 s, 60 s, then every 5 min while the app is open).
- A successful request of any kind flips back to Online immediately and triggers the queue.

Banner copy:
- Offline: "You're offline. Showing what was saved at 14:32. You can still add new items."
- Server error: "The server isn't responding. Showing saved data."
- Stale-but-online: no banner; the screen shows "Updated just now" or "Updated 3 min ago" in its footer.

---

## 7. Data model and sync

### 7.1 Local database (Room)
Every row also stores `syncedAt` (when it last came from the server). Fields follow the API's own names.

| Table | Key fields (from the API) |
|---|---|
| `items` | `id`, `title`, `body`, `is_task`, `done`, `done_at`, `due_at`, `snoozed_until`, `project_id`, `parent_id`, `archived`, `source`, `created_at`, `updated_at`, plus local: `pending` (bool), `localId`, `bodyTruncated` |
| `item_tags` | `item_id`, `tag_name` (tags are sent and shown by name) |
| `item_status` | `item_id`, `status` (open / waiting / overdue / done / placeholder), `days_overdue`, `waiting_on` — from `tasks/view` and `tasks/statuses` |
| `projects` | `id`, `name`, `parent_id`, `archived`, health and counts from `projects/{id}/view` |
| `tags` | `name`, `item_count` |
| `dependencies` | `blocker_id`, `blocked_id` (from `graph`) |
| `pins`, `priorities` | `item_id`, `level` (urgent / high / medium / low) |
| `saved_views` | `id`, `name`, `state` (tab, group, order, mine, showDone, q, source) |
| `changes` | the activity feed rows: `id`, `item_id`, `item_title`, `op`, `actor`, `at`, `diff`, `review` |
| `inbox_changes` | unreviewed agent changes with their diff |
| `sources` | `name`, `state`, `age_secs`, `remote` (from `nav/counts`) |
| `nav_counts` | inbox, tasks, notes, today |
| `attachments_meta` | id, item id, name, mime, size (files are fetched on demand) |
| `outbox` | queued actions, see 7.5 |
| `sync_state` | per-endpoint `lastSuccessAt`, `lastAttemptAt`, `lastError` |

Search (offline): use a Room FTS table over `title` and `body` of cached items so Search works with no connection (results marked "From saved data"). Server-side features such as "Not synced yet" remote hits need the server and are hidden offline.

### 7.2 What is downloaded, and when
The server already has one read endpoint per screen. The app uses them rather than many small calls.

| Screen / need | Endpoint | Notes |
|---|---|---|
| Counts, sources, sidebar | `GET /api/v1/nav/counts` | tiny; refreshed most often |
| Today | `GET /api/v1/today/view` | act-now, rest of week, by-project table, charts data, recent changes, snooze returns |
| Tasks | `GET /api/v1/tasks/view` (`include_done=true` when "Show done") | capped at 2000 rows by the server; includes status, project, tags, priority |
| Status of specific ids | `GET /api/v1/tasks/statuses?ids=` | up to 100 ids; used for search results and the palette |
| Item page | `GET /api/v1/items/{id}/view` | item, rendered Markdown, relationships, links, last change, priority |
| Item extras | `GET /api/v1/items/{id}/history`, `/comments`, `/attachments`, `/links` | fetched when the tab opens |
| Notes list | `POST /api/v1/queries/find-items` (`is_task=false`, compact) | list of notes; full body on open |
| Projects | `POST /api/v1/projects/list`, `GET /api/v1/projects/{id}/view` | |
| Tags | `POST /api/v1/tags/list` | |
| Map / Tree | `GET /api/v1/graph` | nodes with status and edges |
| Upcoming | `POST /api/v1/queries/find-items` with due ranges | month/week/agenda |
| Inbox | `GET /api/v1/inbox/changes`, plus Today's act-now, snooze returns and source problems | the badge count equals the list |
| Activity | `GET /api/v1/activity/feed` (limit, offset, days) | |
| Agents | `GET /api/v1/agents/connected-keys`, `/agents/rules`, `/agents/list`, `/agents/messages` | view-only offline |
| Sources | `GET /api/v1/sources`, `/sources/sync-rules` | |
| Insights | `POST /api/v1/queries/summarize`, `/queries/stats` | |
| Search | `POST /api/v1/queries/search` | online; offline falls back to local FTS |
| Palette ("Jump") | `GET /api/v1/palette?q=` | online; offline searches the local database |
| Saved views, pins, priorities | `GET /api/v1/saved-views`, `/pins`, `/priorities` | |
| Export | `GET /api/v1/export` | downloads a JSON file from Settings |

Refresh triggers: app open, pull-to-refresh, returning to the app after 60 s, a timer while a screen is visible (Today and Inbox every 60 s, others every 5 min), and after the queue finishes. No live connection is held open (the web app also avoids server-sent events).

### 7.3 Reconciling downloads into Room
- Each endpoint's response is treated as authoritative for what it covers. Rows the response contains are inserted or updated; rows that endpoint covers but no longer returns are removed (for example a task that was completed or archived elsewhere). This is done per scope (for example "open tasks"), never globally.
- **Pending rows are never touched by a refresh.** They are only changed by the queue (7.5).
- Whole-set refresh is the version 1 approach because the API has no "changed since" filter. The server caps the Tasks set at 2000. **Server change D2** (an `updated_since` filter or change feed) would make this incremental later.
- A refresh runs in one database transaction so a screen never shows a half-updated set.

### 7.4 Freshness
Every screen footer shows "Updated {ago}" from `sync_state`. Older than 24 h while offline adds a stronger note ("Saved data is from yesterday").

### 7.5 The outbox (creating while offline)
One row per queued action.

| Field | Meaning |
|---|---|
| `id` | local sequence number (defines order) |
| `type` | `create_item`, `create_project`, `create_tag` |
| `payload` | the request body |
| `idempotencyKey` | a UUID generated when the action is queued, sent as `idempotency_key` |
| `state` | `pending` → `sending` → `done` / `needs_attention` |
| `attempts`, `nextAttemptAt`, `lastError` | retry bookkeeping |
| `localRef` | the temporary id used by the screens |
| `followUps` | extra calls that belong to the same create (see below) |

**Creating an item** uses `POST /api/v1/items` with `title`, `body`, `project_id`, `tags`, `is_task` and `idempotency_key`. Two more things the user can set are not accepted by that call and need follow-up requests after the item exists:
- a **due date**: `PATCH /api/v1/items/{id}` with `due` (a repeated PATCH to the same value is harmless);
- a **priority**: `POST /api/v1/items/{id}/priority`.

The create and its follow-ups form one unit. If the create succeeds but a follow-up fails, the retry sends the create again (the same idempotency key returns the same item, so no duplicate) and then repeats the follow-ups.

**Temporary ids.** A queued item has a local id such as `local:3f2a…`. It appears in lists and on its own item page marked Pending. If a queued task points at a queued project, the payload refers to the project's temporary id, and the worker waits for the project to be created, then swaps in the real id.

**Sending.** FIFO. WorkManager runs the worker when a network is available, with exponential backoff. The worker also runs when the app is opened online. After each success the pending row is replaced by the real item from the response, and the badge disappears.

**Outcomes**
| Server answer | What the app does |
|---|---|
| 2xx | mark done, replace the pending row |
| timeout / no network / 5xx | keep, retry later; the user sees Pending |
| 401 | pause the whole queue, ask the user to sign in again |
| 403 (scope) | mark **needs attention**: "This key can't create items" |
| 404 (a project or tag the item pointed at was deleted) | needs attention with the message, offering "Create without project" or Discard |
| 422 (validation) | needs attention with the field and reason; the user can edit the pending item (allowed, because it is still local) or discard it |
| 429 | wait the server's retry time, then continue |

**Pending items can be edited and deleted by the user**, because they exist only on the phone. This is the one exception to "no edits offline" and it is explicit in the UI.

**Never lost:** the queue is a Room table, so it survives restarts, crashes and reboots. Signing out with Pending items asks for confirmation.

**Queue screen:** Settings → "Waiting to send (3)" lists each pending action with its state, last error, Retry and Discard.

---

## 8. Offline behaviour for every action

When Offline (or Server error), these are **disabled** with a lowered opacity and a snackbar on tap, "You're offline. This needs a connection":

- Edit title or body; checklist ticking in a body.
- Complete, reopen, snooze, unsnooze, archive, restore, delete, duplicate.
- Change due date, project, priority, tags, parent on an existing item.
- Pin and unpin.
- Add or remove dependencies and links; add comments; upload or delete attachments.
- Inbox: accept, revert, accept all.
- Project rename, move, archive; tag merge or delete.
- Agent rules, key management, sources "Sync now", any Settings that change the server.
- Archive: restore and delete for good.
- Saved views: create or delete.

These stay **enabled** offline:
- Everything that only reads, including search over saved data.
- Creating a task, note, project or tag.
- Editing or deleting a **Pending** item.
- Local-only app settings (theme, text size, default screen).

Disabled controls use the same disabled look as the web app and keep their accessibility label plus "unavailable offline".

---

## 9. Screens and features

The web app's own structure is kept. On a phone, navigation is the same as the web phone layout: a **bottom bar** with Today, Inbox, Tasks, Notes, Map, a **Menu** button for everything else, and a floating **+** button for quick add. On larger screens see section 11.

For each screen: what it shows, where the data comes from, offline behaviour, and states (loading skeleton, empty, error).

### 9.1 Today
- **Act now:** overdue and due-today tasks, each with status icon, source tag, project, "N days overdue", Complete and Snooze (online only).
- **What's holding things up:** the longest waiting chain with the item and what it waits on.
- **Rest of this week**, **Open work by project** (table: open, overdue, waiting, done, progress), **Created vs done** chart (14 days), **This week** numbers, **Recent changes**, **Back from snooze**.
- Capture field at the top: "Call Sam fri #payments" with live highlights (date, tag, priority) that can be tapped to undo (same as the web).
- Data: `today/view`. Offline: shows saved data; Complete and Snooze disabled; capture creates a queued item.

### 9.2 Inbox
- One list that merges four kinds of entries, with filter tabs All / Agent changes / Sources / Due and a count on each:
  agent changes awaiting review (who, what, field-by-field diff in words, Accept and Revert), sources that need attention (needs setup, failing, stale), overdue and due-today items, and items back from snooze.
- The tab-bar badge shows the same total the list shows.
- Data: `inbox/changes`, `today/view`, `nav/counts`. Offline: read-only.

### 9.3 Tasks
- Header with title, "N open · N done".
- Tabs: All open, Overdue, Due today, Waiting, No due date, each with a count; plus **saved views** as extra tabs.
- Filter box (title, #tag, project), "Assigned to me", "Show done".
- **Group by** Project / Status / Due / None, and **Display** (order: default, due date, priority, title; source filter).
- On a phone the filters live in a **Filter and display** bottom sheet, like the web phone layout.
- Rows: status icon, title, tags, priority label, due date or "No date", source tag. Selecting rows enables bulk actions (online only).
- **Save as view** stores the current settings (online); saved views are cached for offline.
- Pull to refresh. Tap opens the item.
- Data: `tasks/view`, `saved-views`, `priorities`.

### 9.4 Notes
- List grouped by recency ("Today", "This week", "Earlier"), a filter field, pinned notes on top.
- Tapping a note opens a full-screen reader (the web phone behaviour) with a Back button; **Edit** opens a Markdown editor with the insert toolbar (`[[`, checkbox, `#`, `@`). Editing is online only.
- New note works offline (queued). Wiki links `[[Title]]` resolve against cached notes.
- Markdown rendered natively (headings, lists, task boxes, links, code), not as a WebView, to stay light and match the type scale.

### 9.5 Item page
- Title with status icon, breadcrumb (project › parents), **key facts** (status, due date, type, priority, project, source), body (rendered Markdown with tickable task boxes online), **Waits on / Holds up** with their statuses, children with progress, links, tabs for **History**, **Comments**, **Attachments**, **Syncs** (for synced sources).
- Action bar: Complete, Snooze, Archive, More (Duplicate, Pin, Move, Priority, Add dependency…). All online only.
- Pending items show a "Waiting to send" banner and can be edited or discarded.
- Data: `items/{id}/view` plus the extras. Synced items from read-only sources are shown with the same "can't edit here" notes as the web.

### 9.6 Upcoming
- Month, Week and Agenda views. Chips show status icon and tint (overdue red, waiting amber). A "Next 14 days" list. Overdue banner at the top. Drag-to-reschedule on the web becomes "Change date" in a date picker (online only).
- Data: `queries/find-items` ranges, `tasks/statuses`.

### 9.7 Projects and Project page
- Projects list: health (on track / at risk / off track from overdue and blocked work), progress bar, open / overdue / waiting counts, next due, Create project (works offline, queued), Rename and Archive (online).
- Project page: status updates timeline, target date, blockers, next due, open tasks, notes, burn-up chart.
- Data: `projects/list`, `projects/{id}/view`, `projects/{id}/updates`.

### 9.8 Tags
- Tag list with counts and use bars, a "create tag" field (works offline), merge and delete (online).

### 9.9 Map and Tree
- **Map:** on a phone defaults to the **List** (item, "waits on", blocker), with a note that the graph needs a wider screen, exactly like the web. On tablets the column graph (Can start now / Waiting / Waiting on waiting) with arrows is available. A "Longest wait" banner shows the chain.
- **Tree:** expandable hierarchy with status and progress.
- Data: `graph`.

### 9.10 Insights
- Open work table with a "rows" selector (project / assignee / source / tag / due), created-vs-done chart (4 weeks or a quarter), workload by source, who changed things this week, Export CSV (shares the file through Android's share sheet).
- Data: `queries/summarize`, `queries/stats`, `activity/feed`.

### 9.11 Activity
- Feed grouped by day with filters (Everyone / People / Agents, action, kind) and Export CSV. Each row: avatar (YO or AI), "You archived …", the diff in words ("Due date: none → Tue 6 May"), time.
- Data: `activity/feed`.

### 9.12 Agents
- Live agents, changes today and this week, tool set, **Review rules** switches (online only), keys and sessions, messages between agents.
- Data: `agents/connected-keys`, `agents/rules`, `agents/list`, `agents/messages`.

### 9.13 Sources
- Source table: name, state, last good sync, last attempt, Sync now (online), Connect or edit. A Sync rules card (read-only). Connecting a source is done in the web app; the app links to it.
- Data: `sources`, `sources/sync-rules`.

### 9.14 Archive
- Archived items with who archived them and "removed in N days"; Restore and Delete for good (online), Empty archive with a typed confirmation.

### 9.15 Search
- Query box with filters Everything / Tasks / Notes / Not synced, sort (best match, recently edited, due date), a top result card, grouped results with status icons, highlighted matches, plain-text snippets.
- Offline: searches the local database and says so. "Not synced yet" (remote hits) needs the server.

### 9.16 Jump (command palette)
- Opened from the search button. Prefixes `#tag`, `project:x`, `source:x`, `>command`, `@person`. Rows with status icons, source names, a preview panel on wide screens. Offline: searches local data; commands that need the server are disabled.

### 9.17 Quick add
- Floating + button opens a bottom sheet: title, optional notes, Task / Note switch, project, "Recognised 3 things" chips for dates, `#tags` and `!priority` that can be undone with a tap. **Works offline** (queued). Opened also by the share sheet and the app shortcut.

### 9.18 Settings
- **Account:** server URL, key prefix, scope, connection state, Sign out, Change server.
- **Sync:** last sync times, "Waiting to send (N)" queue screen, Refresh now, Clear saved data.
- **Appearance:** theme (System / Light / Dark), text size follows system.
- **Data:** Export (downloads the JSON from `/export` and offers to share it).
- **Notifications:** local reminders for due and overdue items (section 10).
- **Security:** optional app lock, hide content in recents.
- **About:** version, licences, link to documentation.
- Server-side settings (keys, master key, sources, access control) are not recreated in version 1; "Open in browser" links to the web Settings.

### 9.19 Welcome / empty states
- First run after connecting: a short checklist (connect a source, add a task, install the share target), with the same empty-state wording as the web app.

---

## 10. Android-native features

- **Share target:** share text or a link from any app → quick add sheet (Task or Note). Works offline.
- **App shortcuts** (long-press the icon): New task, New note, Today.
- **Deep links:** `notesmcp://item/{id}` and `notesmcp://connect?url=…&key=…` (for QR setup).
- **Local reminders:** due and overdue notifications scheduled from the cached data, so they work offline. A daily summary ("3 due today, 1 overdue") at a user-chosen time. Version 1.1 if time is short.
- **Home-screen widget** (Today list): version 2.
- **System integration:** back gesture, edge-to-edge, per-app language, dark theme following the system, text size follows system up to 200%.

---

## 11. Design system parity

The app must look like the web app, not like generic Material. These are the web's actual tokens (`ds.css`).

### 11.1 Colour
| Token | Light | Dark |
|---|---|---|
| background | `#f4f3ef` | `#141311` |
| surface (panels, rows) | `#fbfaf8` | `#1b1a17` |
| sidebar | `#eeede8` | `#181714` |
| selected | `#e1ded6` | `#2a2823` |
| ink (text) | `#16140f` | `#ece8df` |
| ink-2 (secondary) | `#56524a` | `#b8b2a5` |
| ink-3 (tertiary) | `#625e55` | `#a39d90` |
| line | `#dcd9d0` | `#2f2d28` |
| control border | `#8c877e` | `#6d685d` |
| strong line | `#8f8a80` | `#7a7569` |
| signal (overdue, error) | `#a62b22` | `#f26b5d` |
| signal soft | `#f8e3e0` | `#3a2220` |
| wait (waiting, caution) | `#7d540a` | `#d6a447` |
| positive (done, ok) | `#356a40` | `#7fb08a` |
| agent | `#3c5a80` | `#8da8ce` |
| agent background | `#e4eaf3` | `#232b38` |
| text on ink | `#fbfaf8` | `#141311` |

Rules carried over: green means done only; red means "act now" only; state is never colour alone (always icon plus words). No dynamic (wallpaper) colour.

### 11.2 Typography
- **Inter** for all UI text, **JetBrains Mono** only for code, ids and key hints.
- Scale (sp): 12 caption, 13 dense/secondary, 14 body, 16 reading text, 20 section heading, 28 page and note title. **Nothing below 12sp.** Numbers use tabular figures.
- Sentence-case labels, no uppercase transforms, no wide letter spacing, no italics in titles.
- Reading width capped near 68 characters on wide screens.

### 11.3 Shape and spacing
- Corner radius: 6dp controls, 10dp panels and cards; fully round only for avatars and the FAB.
- 4dp grid; screen margins 16dp on phones, 24dp on larger screens; list rows 12dp vertical padding.
- Touch targets at least 48dp (the web uses 44 px on touch screens); icon buttons keep a 48dp hit area around a 20dp icon.
- Borders 1dp in the line colours rather than heavy shadows; one soft shadow for menus and sheets.

### 11.4 Components to build (one library, used everywhere)
Status icon (six shapes: open ring, waiting dot-ring, overdue diamond with mark, done filled check, placeholder dashed ring, note document), source tag (two-letter mono box such as MD, GH, AZ, TD), button (default, primary, quiet), segmented control, tab strip with counts, chip (including undoable recognised-token chips), switch, checkbox, text field, search field, list row, panel, table (compact), progress bar, bar chart, skeleton block, toast/snackbar with Undo, bottom sheet, dialog, menu, avatar (YO / AI), kbd-style key hints (tablet with keyboard), banner (offline, error, info), empty state, pending badge.

### 11.5 Motion
Same durations and curve as the web.

| Token | Value | Used for |
|---|---|---|
| fast | 120 ms | hover/press feedback, colour changes, toggles |
| base | 180 ms | list item appear, tab underline, row expand |
| slow | 240 ms | bottom sheets and drawers |
| hold | 600 ms | the typed-confirmation "hold to confirm" |
| easing | `cubic-bezier(0.2, 0.8, 0.2, 1)` | everything (ease-out) |
| shimmer | 1.4 s loop | loading skeletons |

Rules (from the web's own audit):
- No interaction animation longer than 400 ms. Loops (shimmer, spinners) are the only exception.
- **Frequency decides motion.** Switching bottom tabs, opening Jump, typing, scrolling: no animation. Occasional things (sheets, dialogs, undo toast): short standard motion. Rare things (first-run, empty states): may have a little more.
- Dialogs scale in from 0.96 and fade (160 ms); sheets slide up (240 ms); exits are quicker than entrances.
- Press feedback: a subtle scale to 0.97 and a colour change on buttons and rows.
- New rows fade and rise 8dp (180 ms); completing a task animates the icon to the check and the row fades out of the list (180 ms).
- **Reduced motion:** if the system "remove animations" setting is on, drop movement and scaling but **keep colour and opacity changes** (they are feedback, not decoration).
- Shared-element transition list → item (title and status icon) on phones, kept to 240 ms.

### 11.6 Responsive behaviour
Uses Android window size classes, mirroring the web's breakpoints (600, 860, 1100 px):

| Window | Layout |
|---|---|
| **Compact** (phones, under 600dp wide) | Bottom bar + Menu, floating +, one pane at a time (Notes list → reader, Tasks list → item), sheets for filters |
| **Medium** (600–839dp: small tablets, unfolded foldables, phone landscape) | Navigation rail on the left, list and detail side by side where it helps |
| **Expanded** (840dp and up) | Persistent sidebar like the web (nav groups Workspace, System, Sources with live status), content area, optional peek panel for the selected task |

Also: edge-to-edge with correct system-bar insets, keyboard (IME) insets so fields stay visible, landscape layouts, foldable posture changes without losing state, text scale up to 200% without clipping, right-to-left layouts, and the same "Map shows a list on narrow screens" behaviour.

### 11.7 Accessibility
- Every icon-only control and every status icon has a content description (the web uses aria labels: "Overdue", "Waiting", "Done", "Open").
- Contrast at least 4.5:1 for text in both themes; state is never colour alone.
- Correct focus and reading order; TalkBack announces pending badges and offline state; live updates use polite announcements.
- External keyboard support on tablets (the web has J/K, C, Ctrl+K, D shortcuts): Ctrl+K for Jump, C for new, arrow keys in lists.

---

## 12. Server contract and what may need to change

### 12.1 Authentication
- Header: `Authorization: Bearer nmcp_<prefix>.<secret>`. A second accepted header is `X-NotesMCP-API-Key` for clients that strip Authorization.
- Scopes: `read`, `write`, `admin`. The app needs `write` for creating. Admin-only actions (agent rules, sync all) are shown only when the key allows them.
- Loopback bypass does not apply to a phone, so a key is always required. **To verify:** the exact responses for a missing, invalid and revoked key (the web error shape includes a code such as `missing_api_key`).

### 12.2 Errors
JSON with `code` and `message`; validation errors also carry the field and reason; some carry `details` or limits. The app maps: 401 → sign in again, 403 → "this key can't do that" (shows needed scope), 404 → "no longer exists", 409 → conflict message, 422 → show field and reason, 429 → wait and retry, 5xx → server trouble.

### 12.3 Conventions
- Times are ISO 8601 in UTC; show in the device's time zone.
- Lists: `limit` (default 100, max 500), `offset`, and cursor paging with `next_cursor` on `find-items`. `compact=true` returns short body previews.
- A repeated `idempotency_key` on item creation returns the item the first call made. **To verify** whether project and tag creation have an equivalent; if not, the app protects against duplicates by looking up by name before retrying.
- Updating an existing item can send `expected_updated_at` so the server refuses a stale edit with a conflict. Unused in version 1 (no offline edits) but available if D1-style offline edits are ever added.

### 12.4 Suggested server changes (separate work, listed so they are not forgotten)
- **D2 — incremental sync:** an `updated_since` filter or a change-feed endpoint, so refreshes download only what changed and deletions are explicit.
- **D5 — QR connect:** in Settings → Keys on the web, show a QR code containing `notesmcp://connect?url=…&key=…` so first-run needs no typing.
- **Idempotency for project and tag creation** if missing (see 12.3).
- **Return the key's scope** from `whoami` (or a new endpoint) so the connect screen can tell a read-only key from a write key before the user tries to create something.
- **Publish the OpenAPI document** (if the framework can) so the Kotlin client can be generated and checked in CI. **To verify** whether it is exposed today.
- **A push channel** (for example Firebase) is out of scope; without it, "live" means refreshing on open and on timers.

---

## 13. Non-functional targets

These are targets to be measured, not results.

| Area | Target |
|---|---|
| Install size | Under 10 MB from the app bundle on a typical device (fonts and our own icons included, no heavy libraries) |
| Cold start to first screen of saved data | Under 1 s on a mid-range phone (baseline profile) |
| Scrolling | 60 fps on lists of 2000 tasks (paged queries, stable keys, no work in composition) |
| Memory | Never load all item bodies at once; bodies are fetched on open, lists use compact previews |
| Battery | No always-on connection; background work only through WorkManager with network constraints; periodic refresh at most every 30 min when allowed |
| Data use | Per-screen read endpoints; images and attachments on demand only; honour "data saver" |
| Offline | Every screen renders from Room with the network off |
| Privacy | No analytics or third-party SDKs; no network calls except to the user's server |

Security:
- API key in Keystore-backed encrypted storage; never logged; never in backups (`allowBackup=false`, no cloud backup of the database).
- Local database relies on Android file-based encryption. Optional SQLCipher is **D6** (adds roughly 3 MB).
- Optional screenshot and recents protection; optional app lock.
- Sign out wipes the key, database, queue and cached files.

---

## 14. Navigation map

```
Connect (first run)
└─ Main
   ├─ Today ──────── Item
   ├─ Inbox ──────── Item
   ├─ Tasks ──────── Item, Filter & display sheet, Quick add
   ├─ Notes ──────── Reader → Editor (online), New note
   ├─ Map ────────── List / Graph → Item
   └─ Menu
      ├─ Upcoming, Projects → Project, Tree, Insights, Tags
      ├─ Activity, Agents, Sources, Archive
      ├─ Search, Jump
      └─ Settings → Account, Sync (queue), Appearance, Data, Notifications, Security, About
Global: floating + (Quick add), offline banner, share target, shortcuts
```

---

## 15. Testing

Every rule has a positive and a negative test.

- **Unit:** URL normalisation and the HTTP/private-address rule; status calculation; the Markdown and snippet cleaners; the outbox state machine; temporary-id remapping; reconciliation (kept, updated, removed, pending untouched).
- **Database:** Room migrations, FTS queries, transactions during refresh.
- **Contract tests against a real server:** CI starts the repository's own server (`uv run notesmcp --web` with a temporary database) and runs the client against it: every endpoint in section 7.2, the idempotent create (same key twice → one item), 401/403/404/409/422/429 mapping.
- **Offline rule tests** (with a fake connectivity layer):
  - Offline: create works and shows Pending; edit, complete, delete are disabled and do nothing.
  - Reconnect: the queue sends in order; no duplicates when the response was lost (retry with the same key); needs-attention cases surface; 401 pauses the queue.
  - A pending item can be edited and discarded; an existing item cannot.
  - Sign out with pending items asks first.
- **UI tests:** Compose tests for each screen in loading, empty, error, offline and pending states; screenshot tests in light and dark at compact, medium and expanded widths, compared with the web's boards.
- **Motion tests:** durations at or under the budget; with "remove animations" on, movement is gone and colour changes remain.
- **Accessibility:** TalkBack labels present; contrast checks for both themes; touch targets at least 48dp; text scale 200%.
- **Manual device matrix:** a small phone, a large phone, a tablet, a foldable, Android 8 and the latest version.

---

## 16. Milestones

| # | Milestone | Done when |
|---|---|---|
| 0 | **Foundations** | Project, theme tokens, bundled fonts, icon set, component library, connect-screen shell; API client generated or written; contract test harness running against the repo's server; the "To verify" items answered |
| 1 | **Connect and read** | First-run connect and test; secure storage; Room; sync of nav counts, Today and Tasks; Today and Tasks screens with skeletons, empty and error states; connectivity monitor and offline banner |
| 2 | **Read everything** | Item, Notes (reader), Inbox, Activity, Upcoming, Projects, Tags, Map, Tree, Insights, Agents, Sources, Archive, Search and Jump (online plus local fallback); responsive layouts at three widths |
| 3 | **Create and queue** | Quick add (with recognised dates, tags, priority), new note, new project, new tag; outbox, temporary ids, replay worker, needs-attention flow, queue screen; share target and shortcuts |
| 4 | **Online editing** | All online-only actions (complete, snooze, edit, archive, move, priority, pin, comments, links, bulk), with the disabled-offline behaviour from section 8 |
| 5 | **Polish and release** | Motion pass against the web, reduced motion, accessibility pass, local reminders, app lock option, size and startup budgets met, store listing or sideload build |

---

## 17. Open decisions

- **D1** Should any "changes an existing thing" action be allowed offline (for example adding a comment)? Recommendation: no for version 1.
- **D2** Add an incremental sync endpoint on the server? Recommendation: yes, after version 1 ships.
- **D3** Biometric app lock: include in version 1? Recommendation: optional setting.
- **D4** Support self-signed certificates by trusting one fingerprint? Recommendation: version 1.1.
- **D5** QR-code connect (server change)? Recommendation: yes, small and removes the worst typing.
- **D6** Encrypt the local database with SQLCipher? Recommendation: off by default; Android's own encryption is enough for most users.
- **D7** Distribution: sideloaded APK only, or Play Store? Affects signing, listing and the privacy declaration.
- **D8** App name, package name and icon.
- **D9** Is tablet layout a priority for version 1, or phone first with tablet in milestone 5?
- **D10** Local reminders in version 1 or 1.1?

---

## 18. Out of scope for version 1

Provider connectors on the phone, editing or deleting existing items offline, several servers at once, push notifications from the server, iOS, a home-screen widget, attachments upload while offline, voice input, and managing keys, the master key or access control from the app.

---

## Appendix A — Endpoint matrix (all under `/api/v1`)

Reads used by the app: `GET health`, `GET nav/counts`, `GET today/view`, `GET tasks/view`, `GET tasks/statuses`, `GET items/{id}/view`, `GET items/{id}/history`, `GET items/{id}/comments`, `GET items/{id}/attachments`, `GET items/{id}/links`, `GET items/{id}/relationships`, `GET attachments/{id}/file`, `POST projects/list`, `GET projects/{id}`, `GET projects/{id}/view`, `GET projects/{id}/updates`, `POST tags/list`, `GET graph`, `POST queries/find-items`, `POST queries/get-items`, `POST queries/search`, `POST queries/summarize`, `GET queries/stats`, `GET palette`, `GET dates/parse`, `GET inbox/changes`, `GET activity/feed`, `GET agents/connected-keys`, `GET agents/rules`, `GET agents/list`, `GET agents/messages`, `GET sources`, `GET sources/sync-rules`, `GET saved-views`, `GET pins`, `GET priorities`, `GET export`.

Creates (allowed offline, queued): `POST items`, `POST projects/create`, `POST tags/create`; follow-ups `PATCH items/{id}` (due) and `POST items/{id}/priority`.

Writes (online only): `POST items/{id}/done`, `undone`, `snooze`, `unsnooze`, `archive`, `restore`, `duplicate`, `priority`, `pin`, `unpin`; `PATCH items/{id}`, `PATCH items/{id}/body`, `POST items/{id}/body/task`; `POST items/{id}/comments`; `POST links`, `links/remove`; `POST dependencies/add`, `remove`; `POST items/{id}/attachments`, `DELETE attachments/{id}`; `POST inbox/changes/{id}/accept`, `revert`, `accept-all`; `POST projects/rename`, `move`, `archive`, `POST projects/{id}/updates`, `POST projects/{id}/target`; `POST tags/add`, `remove`, `manage`; `POST archive/delete`, `archive/empty`; `POST saved-views`, `DELETE saved-views/{id}`; `POST agents/rules`; `POST sources/sync-all/wait`, `sources/sync-source`; bulk: `POST bulk/snooze`, `bulk/archive`, `bulk/tag`, `bulk/apply`.

## Appendix B — Mapping to the web app's boards

The web phone boards to match are Inbox (20), Map (21), Note (22), Item (23), Tasks (24) and Today (25); the desktop boards cover Today, Insights, Project, Map, Tags, Tree, Projects, Agents, Activity, Sources, Item, Archive, Notes, Connect a source, Settings, Attachment viewer, Welcome, Search, Upcoming, Command palette and quick add, Tasks and Inbox, plus Sidebar, States, Foundations and Components (28–31). Android screens must be reviewed against the matching board at compact, medium and expanded widths, in both themes, before each milestone closes.
