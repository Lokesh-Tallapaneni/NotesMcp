# Notion

The Notion source syncs the pages of one Notion database into NotesMCP and writes your changes back to them. This page is for anyone connecting Notion: how to set up the integration, which database columns NotesMCP reads, and what it cannot do.

## What is synced

NotesMCP reads one database. Each page in it becomes a task in one NotesMCP project named after the database.

NotesMCP finds the right columns (properties) by type. Where a database has several of one type, the one with the usual name wins; otherwise the first of that type is used.

Relations are the exception: a Relation property is read only under its usual name (exactly `Parent item`, `Blocked by` or `Blocking`) or the name set in its setting (see [Relation columns with other names](#relation-columns-with-other-names)). A lone relation named `Parent` is ignored unless `NOTESMCP_NOTION_PARENT_PROPERTY` names it.

| NotesMCP field | Notion property it reads | Preferred name |
|---|---|---|
| Title | The title property | `Name` |
| Body | A Text property | `Body` |
| Done | A Checkbox named Done, Complete or Completed (any case); otherwise a Status property whose **Complete** group, or an option named **Done**, means done | `Status` (for a Status property) |
| Due date | A Date property | `Due` |
| Assignee | A Person property | `Assignee` |
| Status | A Status property, or a Select property | `Status` |
| Tags | A Multi-select property | `Tags` |
| Parent | A Relation property | `Parent item` |
| Blocked by / Blocking | Relation properties | `Blocked by`, `Blocking` |
| Attachments | Files properties | |
| Archived | The page's archived state | |

"Assigned to me" is true when your user ID is in any Person property of the page. Comments are read live from Notion. The people you can assign and `@`-mention are the members of your workspace (bots are left out).

!!! warning "The body is a property, not the page content"
    NotesMCP reads and writes the body as a Text property of the database (preferably one named `Body`). The blocks inside the page, the text you write when you open it, are not read.

If the database lacks a column, the source card says what to add, for example "no due date column: add a Date property named 'Due'" or "no done column: add a 'Done' checkbox, or a Status property with a 'Done' option, to the Notion database". Columns are looked up again on every sync, so a column you add is picked up on the next one.

A file uploaded to Notion links to its page, because Notion's own file links expire within an hour. A file linked from elsewhere keeps its own link.

### Relation columns with other names

If your database uses other names for its parent and dependency relations, name them in settings:

| Setting | Default |
|---|---|
| `NOTESMCP_NOTION_PARENT_PROPERTY` | `Parent item`, used if the database has it |
| `NOTESMCP_NOTION_BLOCKED_BY_PROPERTY` | `Blocked by`, used if the database has it |
| `NOTESMCP_NOTION_BLOCKING_PROPERTY` | `Blocking`, used if the database has it |

A name you set must exist and be a Relation property; otherwise the source fails with an error naming it.

### What you can change from NotesMCP

| Change | What happens in Notion |
|---|---|
| Mark done / reopen | Ticks or unticks the done checkbox, or sets the Status to its done option (the one named **Done**, else the first in the **Complete** group) / the first option of its **To-do** group (without that group, its first option that does not mean done) |
| Body | Replaces the Text property used as the body |
| Due date | Sets or clears the Date property. A time of midnight in the server's time zone is written as a date only. |
| Assignee | Adds the person and keeps the others; clearing removes everyone |
| Status | Sets the Status (or Select) property to the option you name |
| Tags | Adds or removes Multi-select options; others stay |
| Comment | Adds a comment to the page |

If a write targets a column the database does not have, the error names it and suggests adding it. Pages are not created or renamed from NotesMCP.

## Set up the integration

1. Open <https://www.notion.so/my-integrations> and create an **internal** integration in your workspace.
2. Under its capabilities, turn on:
    - **Read content** and **Update content** (reading and writing pages)
    - **Read comments** and **Insert comments** (comments)
    - **Read user information** (the people list; without it the list is empty and the source card says what to turn on)
3. Copy the integration's token.
4. Open the database as a full page, open the `•••` menu, choose **Connections**, and add your integration. Without this, Notion hides the database from the integration and the connection check fails.
5. Copy the database ID from the database's URL: the 32-character hexadecimal string, for example `https://www.notion.so/example/0123456789abcdef0123456789abcdef?v=...`.
6. Find your user ID. With the integration token:

    ```bash
    curl -s https://api.notion.com/v1/users \
      -H "Authorization: Bearer YOUR_TOKEN" \
      -H "Notion-Version: 2022-06-28"
    ```

    Find the entry with your name and copy its `id`.

## Connect Notion

| Field | Setting | Required | What to enter |
|---|---|---|---|
| Integration token | `NOTESMCP_NOTION_TOKEN` | Yes | The internal integration token. |
| Database ID | `NOTESMCP_NOTION_DATABASE_ID` | Yes | The database's ID. |
| Your Notion user ID | `NOTESMCP_NOTION_USER_ID` | Yes | Your user ID. Rows with you in a Person property count as "Assigned to me". |

=== "In the web dashboard"

    1. Open **Sources**, press **Connect a source**, then press **Connect** next to Notion. Or open **Settings › Sources** and open the Notion card.
    2. Fill in the three fields.
    3. Press **Test connection** (or **Test and save** on the card in Settings). NotesMCP reads the database's columns and checks the token. Missing columns are shown as warnings; they do not stop the save.

=== "As settings"

    ```ini title=".env"
    NOTESMCP_NOTION_TOKEN=YOUR_TOKEN
    NOTESMCP_NOTION_DATABASE_ID=0123456789abcdef0123456789abcdef
    NOTESMCP_NOTION_USER_ID=YOUR_USER_ID
    ```

    If you set `NOTESMCP_SOURCES`, add `notion` to that list. Restart NotesMCP.

## How syncing works

- The first sync reads every page of the database. Later syncs read only pages edited since the newest edit already stored, oldest first.
- Notion's edit times have minute precision, so the last minute is read again; this is expected.
- About every six hours NotesMCP lists every page of the database and removes pages that are gone (deleted or moved out).
- By default Notion is synced when its last sync is more than 30 minutes old (`NOTESMCP_NOTION_STALE_SECS`, default `1800`). 50 requests of Notion's rate limit are kept in reserve (`NOTESMCP_NOTION_RATELIMIT_FLOOR`).
- Large databases fill in over several runs; see [Sync limits](index.md#sync-limits).

## Search and import

When a NotesMCP search finds nothing, it can ask Notion's search live and keep only pages of your database. A result can be imported with the `import_item` tool using the page ID (32 hexadecimal characters, with or without dashes). A page from another database is refused. See [Search](../guide/search.md).

## Limits and known gaps

- One database per server.
- The page content (blocks) is not read or written; the body is a Text property.
- No webhook: Notion changes arrive on the next sync.
- Pages are not created or renamed from NotesMCP.
- Reopening a page fails with an error saying so when its Status property has no option that does not mean done.

## Related pages

- [Sources overview](index.md)
- [Projects and tags](../guide/projects-tags.md)
- [Settings reference](../reference/settings.md)
