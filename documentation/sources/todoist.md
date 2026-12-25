# Todoist

The Todoist source syncs your Todoist projects and tasks into NotesMCP and writes your changes back to Todoist. This page is for anyone connecting Todoist: what is synced, the two values to enter, and what cannot be changed from NotesMCP.

## What is synced

| Todoist | NotesMCP |
|---|---|
| Project | A project; a sub-project sits under its parent. An archived project is archived here. |
| Task | A task |
| Task name and description | Title and body |
| Completed | Done, with Todoist's completion time |
| Sub-task | A child of its parent task |
| Due date or date and time | Due date (a date with no time is the start of that day in the server's time zone) |
| Recurring due ("every monday") | The task's repeat, as Todoist words it |
| Labels | Tags |
| Assignee (shared projects) | Assignee, shown by name; "Assigned to me" when it is your user ID |
| Priority, section | Kept in the item's details |
| Comments | Read live from Todoist |
| Project collaborators | The people you can assign and `@`-mention |

Every open task in your account is synced, not only the ones assigned to you. Tasks already completed before the first sync are not imported; a synced task you complete later stays, marked done. A task deleted in Todoist is removed from NotesMCP.

### What you can change from NotesMCP

| Change | What happens in Todoist |
|---|---|
| Mark done / reopen | The task is completed / reopened |
| Due date | The due date is changed or cleared. Changing the date of a recurring task keeps its recurrence; clearing it removes the recurrence too, since Todoist keeps the recurrence in the due date. |
| Repeat | Sets the recurrence with a phrase Todoist reads, such as "every week" or "every weekday". Stopping the repeat keeps the current date. |
| Assignee | Sets the responsible person. Todoist allows this only in shared projects. |
| Labels | Added or removed; other labels stay |
| Comment | Posted on the task. A mention notifies that person in Todoist. |

Todoist owns the repeat: completing a recurring task moves its date in Todoist, and the next sync brings the new date.

Not supported: the body (task description), a status (Todoist has only open and done), and creating, renaming or moving tasks.

## Get your token and user ID

1. In Todoist, open **Settings › Integrations › Developer** and copy your **API token**. It gives full access to your account; keep it secret.
2. Find your user ID. Todoist does not show it in its settings, so ask the API with your token:

    ```bash
    curl -s https://api.todoist.com/api/v1/sync \
      -H "Authorization: Bearer YOUR_TOKEN" \
      -d sync_token='*' \
      -d resource_types='["user"]'
    ```

    Your user ID is the `id` field inside `user` in the answer.

## Connect Todoist

| Field | Setting | Required | What to enter |
|---|---|---|---|
| API token | `NOTESMCP_TODOIST_TOKEN` | Yes | The token from Todoist's Developer settings. |
| Your Todoist user ID | `NOTESMCP_TODOIST_USER_ID` | Yes | Your user ID. Tasks assigned to it count as "Assigned to me". |

=== "In the web dashboard"

    1. Open **Sources**, press **Connect a source**, then press **Connect** next to Todoist. Or open **Settings › Sources** and open the Todoist card.
    2. Enter the token and your user ID.
    3. Press **Test connection** (or **Test and save** on the card in Settings). NotesMCP checks the token with Todoist before saving.

=== "As settings"

    ```ini title=".env"
    NOTESMCP_TODOIST_TOKEN=YOUR_TOKEN
    NOTESMCP_TODOIST_USER_ID=12345678
    ```

    If you set `NOTESMCP_SOURCES`, add `todoist` to that list. Restart NotesMCP.

## How syncing works

- NotesMCP uses Todoist's Sync API. Each run applies what changed since the last one (new, edited, completed and deleted tasks) using a sync token it stores.
- About every six hours, and whenever it has no usable sync token, it reads your whole active task list to catch anything a change list missed.
- Without a sync token (the first sync, or after Todoist rejects an old one), NotesMCP checks each open task it holds that Todoist did not list, one request at a time, to learn whether it was completed or deleted. This stops at the run's budget or Todoist's rate limit and continues on the next run.
- By default Todoist is synced when its last sync is more than 10 minutes old (`NOTESMCP_TODOIST_STALE_SECS`, default `600`). 50 requests of Todoist's rate limit are kept in reserve (`NOTESMCP_TODOIST_RATELIMIT_FLOOR`).

## Search and import

When a NotesMCP search finds nothing, it can search Todoist live with Todoist's `search:` filter. Completed tasks and comments are not searched by Todoist filters. A result can be imported with the `import_item` tool using the task ID. See [Search](../guide/search.md).

## Limits and known gaps

- No webhook: Todoist changes arrive on the next sync.
- The task description cannot be changed from NotesMCP.
- Assigning works only in shared projects; in a project nobody shares, the people list is empty and says "Only shared Todoist projects can assign."
- Tasks are not created, renamed or moved from NotesMCP.

## Related pages

- [Sources overview](index.md)
- [Planning your day](../guide/planning.md): due dates and repeats
- [Settings reference](../reference/settings.md)
