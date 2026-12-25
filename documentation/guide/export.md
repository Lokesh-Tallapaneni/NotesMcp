# Export and your data

This page shows how to download your items, projects, records and their details as one JSON file, what that file holds, how it differs from a full backup, and how long NotesMCP keeps archived items, history and logs. It is for anyone who wants a copy of their data or needs to know what is deleted and when.

## Download an export

1. Open **Settings › Data**.
2. Under **Export**, press **Download JSON**.

The file is named `notesmcp-export-YYYYMMDD-HHMMSS.json`, stamped with the date and time in the server's time zone. It is read at one point in time, so it is consistent even while you or your agents keep working, and it is streamed, so a large workspace does not need much memory on the server.

### Export from a script

The export is also an API call. It needs a key with at least `read` scope, and a key [limited to some projects](../ai/api-keys.md) cannot use it (the export is the whole server):

```bash
curl -fsS -H "Authorization: Bearer YOUR_TOKEN" \
  -o notesmcp-export.json \
  https://notes.example.com/api/v1/export
```

From the server itself, no key is needed unless `NOTESMCP_REQUIRE_AUTH` is on, or agents run on this server (added on the **Agents** page): then a call from the same computer must send a key too, since an agent there could make it.

```bash
curl -fsS -o notesmcp-export.json http://127.0.0.1:8765/api/v1/export
```

The export is an HTTP call only; it is not an MCP tool.

## What the export holds

The file is one JSON object:

```json
{
  "exported_at": "2026-12-25T10:00:00+00:00",
  "export_version": 3,
  "items": [ ... ],
  "projects": [ ... ],
  "tags": [ ... ],
  "...": "..."
}
```

| Key | What it holds |
|---|---|
| `items` | Every item, local and synced, archived and snoozed ones too, each with its `tag_ids` |
| `projects` | Every project |
| `tags` | Every tag |
| `dependencies` | "Blocks" links between items, as pairs of item ids |
| `links` | Other links between items |
| `pinned` | The ids of pinned notes |
| `priorities` | Each item's priority |
| `assignees` | Each item's assignee |
| `project_updates` | Status updates posted on projects |
| `saved_views` | Saved views on Tasks and record tables |
| `plans` | Tasks planned for a day |
| `repeat_rules` | Repeat rules of local tasks |
| `project_targets` | Project target dates |
| `project_stars` | Starred projects |
| `project_people` | The people kept on local projects |
| `attachments` | Details of each attached file, including its `stored_name`, not the file itself |
| `agent_rules` | The review rules you have switched, as `{rule: enabled}`. A rule never switched keeps its default and is not listed |
| `record_types` | Record type definitions |
| `record_type_versions` | Each record type's version history |
| `records` | Every record, archived ones too |
| `record_item_links` | Links between records and items |
| `comments` | Comments kept on local items and records (not deleted ones) |

New sections are added at the end in later versions, and `export_version` goes up; existing keys keep their shape.

**Not in the export:**

- The attached files themselves. Copy the attachments folder; each entry's `stored_name` names its file there.
- Change history (Activity and each item's History).
- The raw data each source sent, and your source credentials and API keys.
- Comments on synced items, which their source keeps.
- Automations and their channels, outbound webhooks, and agents with their conversations and messages.

!!! note "Export is a copy, not a restore point"
    NotesMCP has no button that reads an export back in. To be able to restore the server, take a backup as below.

## Back up everything

For a copy you can restore, run on the server:

```bash
notesmcp --backup ~/notes/notesmcp-backup.db
```

This writes a consistent copy of the database to a new file while the server keeps running. Copy the attachments folder beside it. [Backups and upgrades](../deploy/backups-upgrades.md) covers schedules, restoring and upgrades, and [Database](../deploy/database.md) covers moving between SQLite and Postgres.

## How long NotesMCP keeps things

Housekeeping jobs run in the background and delete old data on these schedules:

| What | Kept for | Setting |
|---|---|---|
| Archived local items (and their attachments) | 90 days in the archive, then deleted for good. `0` keeps them until you delete them | `NOTESMCP_ARCHIVE_RETENTION_DAYS` |
| Change history | 90 days. Kept longer while a change is still listed in Review, while a webhook or an enabled automation has not read it yet, and for each item's "created" entry | Fixed |
| Rejected record writes | 30 days, and at most the latest 500 per project | `NOTESMCP_RECORDS_FAILURE_RETENTION_DAYS` |
| Retry keys of creates (`idempotency_key`) | 30 days (1 to 365) | `NOTESMCP_IDEMPOTENCY_TTL_DAYS` |
| Read agent messages | 90 days | Fixed |
| Unread agent messages to an agent that can no longer read them | 30 days. Other unread messages are never dropped | Fixed |
| Webhook call log and automation history | Delivered entries for a week; the last 100 failed ones | Fixed |
| Database copies made before an upgrade | The 3 newest | `NOTESMCP_MIGRATION_BACKUPS_KEEP` |

Settings › Data, under **This server**, shows the time zone, the database in use and the archive rule. These are set where NotesMCP starts: set the variable, then restart. See [Settings reference](../reference/settings.md).

!!! warning "A turned-off webhook holds history"
    A webhook that is turned off keeps the change history it has not sent, so turning it on can catch up. Delete webhooks you no longer use; see [Outbound webhooks](webhooks.md#manage-a-webhook).

## Delete data yourself

- **Items**: archive them, then use **Delete for good…** or **Empty archive…** on the Archive page. See [Archive, restore and delete](tasks-notes.md#archive-restore-and-delete).
- **Records**: **Delete…** on a record, or for many at once from the table's bulk bar. See [Records](records.md).
- **Comments**: **Delete** on a comment you may change.
- **Attachments**: remove a file from the item page; its stored copy is deleted too.
- **Webhooks and channels**: deleting one also deletes its call log and secrets.
