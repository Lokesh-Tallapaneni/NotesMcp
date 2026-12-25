# Sources

A source is a place NotesMCP reads tasks and notes from: its own local store, a service such as GitHub or Todoist, or a task file in cloud storage. This page explains how sources work, how they sync, and how to turn them on and off. Read it before you connect your first service; then follow the page for that service.

Every source is read into the one database the server uses, next to your local items, and searched there. Your AI clients, the web dashboard and the phone app all see the same items, whichever source they came from.

## The two kinds of source

NotesMCP has two kinds of source. The connect pages show them in separate groups.

| Kind | What it is | Writes go back? | Sources |
|---|---|---|---|
| **Service** | A service you sign in to. NotesMCP syncs it and sends your changes back to it. | Yes, for the fields the service supports | [GitHub](github.md), [Todoist](todoist.md), [Notion](notion.md), [Azure DevOps](azure-devops.md) |
| **File feed** | A task file in cloud storage. NotesMCP reads it on each sync and never writes to it. | No, items are read-only | [Dropbox, Amazon S3, Google Drive](file-feeds.md) |

[Local notes](local.md) is the server's own store. It needs no sign-in, never syncs, and holds everything you create in NotesMCP.

## What belongs to the source

A synced item belongs to its provider:

- Its title, its project and the provider's labels come from the provider on every sync. A resync replaces the provider's labels and keeps tags you added in NotesMCP.
- The fields a provider supports (see the [capability table](#what-each-source-can-do)) are written to the provider first, then stored here. Anything else is read-only.
- Archiving and snoozing are for local items only.
- A synced project cannot be renamed or archived here.
- Relationships a provider carries (parent, blocked by, links) are replaced on each sync; relationships you add by hand in NotesMCP stay.

!!! note "Agents cannot edit synced items by default"
    By default, an AI agent's edit to a synced item is refused, so nothing an agent changes reaches GitHub, Todoist, Notion or Azure DevOps without you. Agents may still create items. The rule is called "Hold agent edits to synced items"; see [Review rules](../guide/review.md#review-rules).

## How syncing works

```mermaid
flowchart LR
    T[Background tick<br/>every 30 s] -->|source older than its stale time| S[Sync the source]
    N[Sync now / Sync all<br/>sync_sources tool] --> S
    C[Source connected<br/>in Settings] --> S
    W[GitHub webhook] --> S
    A[get_agent_context<br/>called by an AI] -->|source older than its stale time| S
    S --> D[(Database)]
```

1. **In the background.** A tick runs every `NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS` seconds (default `30`). On each tick, every connected source whose last sync is older than its **stale time** is synced. The tick only checks; a source with a stale time of 10 minutes is synced about every 10 minutes.
2. **On access.** When an AI client calls `get_agent_context` (the "what is on my plate?" briefing), stale sources are synced in the background, at most once every 10 seconds per source. The briefing answers from what is already stored; the fresh data arrives on the next call.
3. **On demand.** Press **Sync now** on a source, or **Sync all**, on the Sources page. An AI client with an admin key can call the `sync_sources` tool, and scripts can call `POST /api/v1/sources/sync` (see the [REST API](../reference/rest-api.md)).
4. **When you connect a source.** Saving a sign-in starts a sync at once.
5. **From a webhook.** A verified GitHub delivery starts a sync of GitHub. See [GitHub webhooks](github.md#push-updates-with-a-webhook).

Only one sync of a source runs at a time, and at most four sources sync at the same moment. A single run is stopped after 15 minutes.

### Stale times

Each source has a default stale time. Change it with a setting; `0` turns timed syncing off for that source: it no longer syncs because it is out of date, but it still syncs when you ask, when you connect it, and, for GitHub, from a webhook.

| Source | Default stale time | Setting |
|---|---|---|
| GitHub | 600 s (10 min) | `NOTESMCP_GITHUB_STALE_SECS` |
| Todoist | 600 s (10 min) | `NOTESMCP_TODOIST_STALE_SECS` |
| Azure DevOps | 300 s (5 min) | `NOTESMCP_AZURE_STALE_SECS` |
| Notion | 1800 s (30 min) | `NOTESMCP_NOTION_STALE_SECS` |
| Dropbox, Amazon S3, Google Drive | 1800 s (30 min) | `NOTESMCP_BLOB_STALE_SECS` (one value for all three) |

A source shows as **stale** on its card once it has missed two stale times in a row.

### Rate-limit reserve

GitHub, Todoist, Notion and Azure DevOps keep a reserve of 50 requests of their rate limit. Before each sync of that source starts, timed or asked for, NotesMCP checks how many remain; when fewer than the reserve remain, the sync is skipped until the provider's limit resets, so your own requests to the service keep working. When the provider gave no reset time, the skip lasts until another request through that source reports enough requests left, until you save the source's sign-in again (**Test and save** on its card in Settings › Sources), or until NotesMCP restarts. The check is made only before a sync starts, so a sync that starts above the reserve can still use those requests. Change the reserve with `NOTESMCP_GITHUB_RATELIMIT_FLOOR`, `NOTESMCP_TODOIST_RATELIMIT_FLOOR`, `NOTESMCP_NOTION_RATELIMIT_FLOOR` or `NOTESMCP_AZURE_RATELIMIT_FLOOR`.

### Sync limits

GitHub, Notion and Azure DevOps store each page of results as it arrives, oldest change first, and remember how far they got. A run stops after `NOTESMCP_SYNC_MAX_ITEMS_PER_RUN` items (default `5000`) or `NOTESMCP_SYNC_DEADLINE_SECS` seconds (default `120`), reports `partial`, and the next run resumes from where it stopped. A large project fills in over a few runs without holding everything in memory. Todoist uses the same budget when it has to check tasks one at a time after losing its sync token.

A GitHub, Notion or Azure DevOps run cut short by its budget deletes nothing; items deleted upstream are removed by the next complete run.

### Source states

The Sources page and the `list_sources` tool report one state per source:

| State | Meaning |
|---|---|
| `ok` | Synced within its stale time, no error. |
| `never_synced` | Connected, but no sync has finished yet. |
| `stale` | Missed two stale times in a row. |
| `failing` | The last sync failed. The card shows the reason and a **Reconnect** button. |
| `not_configured` | Enabled, but its sign-in is missing. |

## Choose which sources are enabled

`NOTESMCP_SOURCES` is a comma-separated list of source names. When it is not set, every source is enabled, and the ones without a sign-in appear as cards you can connect.

```ini title=".env"
NOTESMCP_SOURCES=local,github,todoist
```

The names are:

| Name | Source |
|---|---|
| `local` | Local notes |
| `github` | GitHub |
| `notion` | Notion |
| `azure` | Azure DevOps |
| `todoist` | Todoist |
| `dropbox` | Dropbox |
| `s3` | Amazon S3 |
| `gdrive` | Google Drive |

An unknown name stops startup with an error that lists the known names. The old name `blob` is refused: name the store (`dropbox`, `s3` or `gdrive`) instead. Restart NotesMCP after changing the list.

Like every setting, `NOTESMCP_SOURCES` can be set in the environment, in `.env`, or as `sources = "local,github"` in `config.toml`. See [Settings](../reference/settings.md).

## Connect a source

You can give a source its sign-in in two ways: in the web dashboard, where it is stored encrypted, or as settings.

=== "In the web dashboard"

    1. Open **Sources** in the sidebar, press **Connect a source** (or **Finish setup** on a source that is not configured yet), then press **Connect** next to the source. You can also open **Settings › Sources** and open the source's card.
    2. Fill in the fields the source asks for. Each provider page lists them and says how to create them.
    3. Press **Test connection** in the connect steps, or **Test and save** on the card in Settings. NotesMCP checks the credentials against the provider before it stores anything. Bad credentials are refused with a message and nothing is saved.
    4. The source starts its first sync at once. The connect steps also offer **Run first sync** to start it yourself.

    Saved values are encrypted with the master key. If the server has no master key to unlock them, the forms are turned off and the page tells you where to put the key. To change a sign-in later, use **Edit sign-in** in the source's ⋯ menu on the Sources page; leave a box blank to keep the saved value.

    Changing a sign-in needs a person's admin key or a signed-in browser; an agent key cannot change where its writes go.

=== "As settings"

    Set the source's variables in the environment, in `.env`, or in `config.toml` (lower case, without the `NOTESMCP_` prefix, for example `todoist_token = "YOUR_TOKEN"`). Each provider page lists the variable names.

    ```ini title=".env"
    NOTESMCP_TODOIST_TOKEN=YOUR_TOKEN
    NOTESMCP_TODOIST_USER_ID=12345678
    ```

    Every source is offered while `NOTESMCP_SOURCES` is unset. If you set it, add the new source's name to your list rather than replacing it, or the sources left out stop syncing.

    NotesMCP reads `.env` from the folder it starts in. To set them in a shell instead, `export` each one in the shell that starts NotesMCP. Restart NotesMCP to apply them.

!!! tip "Settings win over the web dashboard"
    A value set in the environment, `.env` or `config.toml` overrides the one saved in the web dashboard. The form shows such a field as "set by environment" and does not let you edit it.

## Disconnect a source

1. On the **Sources** page, open the source's ⋯ menu and choose **Disconnect…** (or press **Disconnect…** in its form under **Settings › Sources**).
2. The dialog says how many items the source has in NotesMCP. By default they stay: you can still read and search them, and the source shows as not configured until you connect it again.
3. To remove them too, tick **Also delete these N items from NotesMCP** (N is the count). The box is shown only when the source has items. This also deletes their attachment files. Deleted items cannot be brought back; connecting again pulls them in again.
4. Press **Disconnect**.

Disconnecting forgets the sign-in saved in the web dashboard and stops syncing. Nothing changes in the provider. A field set in the environment, `.env` or `config.toml` cannot be removed from the web dashboard: the source stays connected until you remove that setting and restart.

## What each source can do

This table comes from each source's manifest and the writes its code accepts. "Yes" means you can change that field from NotesMCP (the web dashboard, the phone app or an AI client) and the change is written to the provider.

| | GitHub | Todoist | Notion | Azure DevOps | File feeds |
|---|---|---|---|---|---|
| Mark done | Yes | Yes | Yes | Yes | No |
| Reopen | Yes | Yes | Yes | No (set the status instead) | No |
| Body | Yes | No | Yes | No | No |
| Due date | No (GitHub has none) | Yes | Yes | Yes | No |
| Assignee | Yes | Yes | Yes | Yes | No |
| Status | Yes (close reason) | No | Yes | Yes | No |
| Repeat | No | Yes | No | No | No |
| Labels / tags | Yes | Yes | Yes | Yes | No |
| Read comments | Yes | Yes | Yes | Yes | No |
| Add comments | Yes | Yes | Yes | Yes | No |
| Live search of items not yet synced | Yes | Yes | Yes | Yes | No |
| People (assignee picker, `@` mentions) | Yes | Yes | Yes | Yes | No |
| Attachments shown | No | No | Yes (file properties) | Yes (attached files) | No |
| Webhook | Yes | No | No | No | No |

A write the provider does not support is refused with the `read_only` error, naming the provider and the action (for example "Azure DevOps cannot reopen a done item"). See [Errors](../reference/errors.md).

Local notes support every field, because they live here.

### Live search and import

When a text search finds nothing in NotesMCP, it asks the services live for matching items that were never synced (`search_items` with `remote` set to `auto`, the default; `always` asks even when there are local matches, `off` never asks). A result can be brought in with the `import_item` tool, after which it is an ordinary synced item. See [Search](../guide/search.md).

### References

Items have a short reference you can quote and search for. GitHub issues read as `repo#42` and Azure DevOps work items as `AB#1234`, the forms those services use. Every other item reads as `#123`, a number this server gives it.

## Credentials at a glance

| Source | Fields | Required |
|---|---|---|
| [Local notes](local.md) | none | |
| [GitHub](github.md) | Personal Access Token, GitHub username, Owners/orgs, Webhook secret | the first three |
| [Todoist](todoist.md) | API token, Your Todoist user ID | both |
| [Notion](notion.md) | Integration token, Database ID, Your Notion user ID | all three |
| [Azure DevOps](azure-devops.md) | Azure DevOps org, Project name, Personal Access Token, Your UPN | all four |
| [Dropbox](file-feeds.md#dropbox) | App key, App secret, OAuth refresh token, File path | the first three |
| [Amazon S3](file-feeds.md#amazon-s3) | Bucket name, Region, Access key ID, Secret access key, Object key, Session token | the first four |
| [Google Drive](file-feeds.md#google-drive) | OAuth client ID, OAuth client secret, OAuth refresh token, File ID | all four |

## Request timeouts

Each provider's HTTP requests wait up to 30 seconds for an answer. Change it with `NOTESMCP_GITHUB_REQUEST_TIMEOUT`, `NOTESMCP_TODOIST_REQUEST_TIMEOUT`, `NOTESMCP_NOTION_REQUEST_TIMEOUT`, `NOTESMCP_AZURE_REQUEST_TIMEOUT`, or `NOTESMCP_BLOB_REQUEST_TIMEOUT` for the three file feeds.

## Adding a source

Each source is one folder under `src/notesmcp/sources/`. An installed package can also add one when `NOTESMCP_PLUGINS=1` is set. See [Adding a source](../develop/adding-a-source.md).

## In this section

- [Local notes](local.md): the server's own store, and how local items differ from synced ones.
- [GitHub](github.md): issues and pull requests, the token, sync and webhooks.
- [Todoist](todoist.md): tasks, projects, repeats and the sync token.
- [Notion](notion.md): one database, its properties and how they map to fields.
- [Azure DevOps](azure-devops.md): work items, states and deletions.
- [File feeds (Dropbox, Amazon S3, Google Drive)](file-feeds.md): the task file format and each store's credentials.
