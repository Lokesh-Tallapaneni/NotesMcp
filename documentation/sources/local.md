# Local notes

Local notes is NotesMCP's own store: every task, note, project and tag you create in NotesMCP lives here. This page is for anyone who wants to know what "local" means and how local items differ from synced ones.

## What it is

- **Name:** `local` (in `NOTESMCP_SOURCES` and in the `source` field of an item)
- **Shown as:** Local notes, short code `MD`
- **Sign-in:** none. It is always ready and never appears in the sign-in forms.
- **Sync:** none. It has nothing to pull and never goes stale. On the Sources page its row shows its item count, **Live** as its last good sync, and no **Sync now** button.

Local items are stored in the server's database (a SQLite file, or Postgres when you set `NOTESMCP_DATABASE_URL`). See [Database](../deploy/database.md) and [Backups and upgrades](../deploy/backups-upgrades.md) for where that is and how to back it up.

## Local items compared with synced items

| | Local items | Synced items |
|---|---|---|
| Title, body, due date | Change freely | Only the fields the provider supports, written to the provider first ([table](index.md#what-each-source-can-do)) |
| Project | Any local project | Comes from the provider on every sync |
| Archive, snooze | Yes | No |
| Repeat | Kept here | Kept by the provider (Todoist only) |
| Assignee | A name from the project's own people list, which you can add to | A person the provider knows |
| Comments | Kept here | Read from and written to the provider |
| Delete | Yes | Removed here when the provider deletes it |
| Agent edits | Applied and listed in Review; agents may create local notes by default | Refused by default ("Hold agent edits to synced items") |

A change to a synced item that only local items allow (for example archiving a GitHub issue) is refused with the `read_only` error: "Only local items can be changed this way; this one comes from GitHub."

## Items from file feeds

Dropbox, Amazon S3 and Google Drive are read-only. Items you create in NotesMCP while those sources are connected are local items; the task file is never written. See [File feeds](file-feeds.md).

## Enabling it

`local` is enabled whenever `NOTESMCP_SOURCES` is unset. When you set the list, include `local`, as every example in these pages does:

```ini title=".env"
NOTESMCP_SOURCES=local,github
```

## Related pages

- [Tasks and notes](../guide/tasks-notes.md): creating and editing items
- [Projects and tags](../guide/projects-tags.md): organizing local items
- [Sources overview](index.md): how synced sources work
