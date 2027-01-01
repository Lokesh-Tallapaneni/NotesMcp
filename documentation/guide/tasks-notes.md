# Tasks and notes

Every entry in NotesMCP is an *item*: a **task** (something to finish, with a circle to complete it) or a **note** (text you keep). This page shows how to create, edit, complete, repeat, assign, comment on, attach files to, archive and delete items, on the web and, where it differs, on the phone.

## Add a task or note

You can add an item from almost anywhere:

- **Today's capture box** (top of the Today page): type a line and press **Add**.
- **The new item dialog**: press ++c++ on any page, or use the **+** button. Pick **Task** or **Note**, type a title, and press **Create**. **Create and add another** (++ctrl+enter++ or ++cmd+enter++) keeps the dialog open with the same kind, project and details. **Add details** opens fields for notes, a project and a due date.
- **A project page**: the **Add task** box adds the task to that project.
- **The Notes page**: **New note**.
- **Search**: when a search finds nothing, it can offer **Create task "…"** with what you typed.

Tasks you add without a project and without a due date land in the [Inbox](planning.md#the-inbox).

### Words the capture box reads

The capture box and the new item dialog read dates, times, tags, priority, a project and a repeat out of the title as you type. Each one shows as a highlighted chip; click a chip to keep its words as plain title text instead.

| You type | It sets |
|---|---|
| `#payments` | Tag `payments` (created if new) |
| `today`, `tomorrow`, `tmrw`, `next week`, `fri`, `next thu`, `this monday`, `in 3 days`, `in 2 weeks`, `dec 24`, `24th of december`, `2026-12-24` | The due date |
| `4pm`, `at 9:30 am`, `!14:00`, `tomorrow 16:00` | The time of day on the due date. A 24-hour time counts only right after a day or with `!` in front, so "John 3:16" stays a title |
| `p1`, `p2`, `p3`, `p4` | Priority Urgent, High, Medium, Low |
| `!urgent`, `!high`, `!medium` (or `!med`), `!low` | The same priorities, by name |
| `project:Home`, `project:Work/API`, `project:"Garden plans"` | The project, by name or path. A name two projects share matches neither, so the item is never filed by a guess |
| `every day`, `every weekday`, `every 2 weeks`, `every other month`, `every year` | A repeat (1 to 365 units) |

For example, `Call Sam fri 4pm p1 #payments` adds the task "Call Sam", due Friday at 16:00, priority Urgent, tagged `payments`.

Dates and "today" follow the server's time zone (`NOTESMCP_TIMEZONE`, by default the computer's own zone). Settings › Data shows which zone is in use.

## Edit an item

Open an item (click its title) to see its page. Click the title or the text to edit them; the text is Markdown. The properties beside it are:

| Property | What it holds |
|---|---|
| Type | Task or Note. A note has **Make it a task**. Only a task has a due date or a repeat: if you create a **Note** with a date typed in its title, it is refused, and a repeat phrase is taken out of the title but not kept. Pick **Task** for those. Over the API, a create that does not say which it is becomes a task when it has a due date or a repeat |
| Project | The project it belongs to, picked by path ("Data › API") |
| Due date | A day, and optionally a time. The picker accepts typed words such as "next thu" |
| Priority | Urgent, High, Medium or Low |
| Plan for | A day you mean to work on it, without making it a deadline. See [Plan a task for a day](planning.md#plan-a-task-for-a-day) |
| Repeat | Daily, Every weekday, Weekly, Every other week, Monthly, Yearly |
| Assignee | Who it is assigned to |

Due date, Plan for, Repeat, Priority and Assignee are for tasks only. Properties with no value stay out of the way under **Add property**; pick one there to set it. **Add property › File** attaches a file.

To change many tasks at once, select them on the Tasks page (++shift+x++ or the row checkboxes) and use the bar that appears: **Complete**, **Snooze…**, **Move…**, **Due…**, **Tag…**, **Assign…** and **Archive**.

!!! note "Synced items"
    For an item from GitHub, Todoist, Notion or Azure DevOps, NotesMCP writes your change to the source first, and only the fields that source supports can change. See [What each source can do](../sources/index.md).

### Checklists inside a note

A Markdown checklist line (`- [ ] buy milk`) shows as a checkbox. Click it to tick or untick that line without opening the editor. If the note changed since you loaded it, the click is refused, so a click never ticks the wrong line.

### Links between items

- Write `[[Note title]]` to link to the note with that title (case does not matter). An unknown title offers to create the note, and the link connects by itself as soon as an item has that title. A title several notes share links to a search.
- Renaming a note keeps the links to it: its old title still finds it, until another item takes that title. Links already made stay on the renamed note even then.
- `[[Note title#Heading]]` opens the note at a heading, and `[[Note title|other words]]` shows other words. A `#` starts a heading only right between two words, so `C# notes` and `Fix #12` stay whole titles.
- Write `#123` to link to the item with that number, when it exists.
- The item page shows "Mentioned in" for items that link to it.

## Item numbers and refs

Every item gets a number when it is first stored, and the number is never reused. An item's *ref* is how you quote it:

| Item | Ref |
|---|---|
| A local item | `#123` |
| A GitHub issue or pull request | `repo#42` (the repository name and the issue number) |
| An Azure DevOps work item | `AB#1234` |
| Other synced items | `#123` |

The ref appears on list rows and the item page. Type a ref in [search](search.md) to find that item.

## Complete and reopen

- Click the circle beside a task, press ++x++ on the focused row, or use **Complete** on the item page.
- **Reopen** on a done task's page opens it again.

A toast names the task ("Completed: Pay rent") and offers **Undo**.

Over the API, completing a note is refused, and so is completing a task that still has open blockers unless you pass `force: true`.

## Repeat a task

Set **Repeat** on a task, or write a repeat phrase in the capture box. When you complete a repeating local task, NotesMCP keeps the done task and creates the next copy with the same title, text, project, tags and priority, due at the next occurrence:

- The next date steps from the old due date, so "the 1st of every month" stays on the 1st even when you finish late. A task finished several periods late jumps to the next future date.
- "Every weekday" skips Saturday and Sunday in the server's time zone, and weekly repeats keep the same weekday and hour across daylight-saving changes.
- Reopening the completed task archives the copy it created, while that copy is still open.

Only tasks repeat. Local tasks keep their repeat on this server; Todoist tasks keep it in Todoist, and NotesMCP sends the rule there. Completing a repeating Todoist task makes no copy: Todoist moves the task to its next date, and the next sync brings that date. Other synced sources cannot repeat.

## Priority

Priority is Urgent, High, Medium or Low. Set it under **Priority**, with `p1` to `p4` or `!high` in the capture box, or in bulk from the Tasks page. The Tasks page can order by priority (**Display › Order › Priority**).

## Assign a task and mention people

**Assignee** picks a person from the project's people:

- A synced project's people come from its source (refreshed on every sync), and assigning there assigns in the source.
- A local project keeps its own list under **People** on the project page: type a name and press **Add person**.

When nobody can be assigned in a project, **Add property** does not offer Assignee.

To mention someone, type `@` in a note or comment and pick a name from the suggestions. The mention is stored as `@[Name](person:id)`; each source writes it as its own native mention, so the source notifies that person. Search with `mention:Name` to find items that mention someone.

## Comments

The **Comments** section at the bottom of an item page shows its comments. Type in **Write a comment** and press **Comment**.

- On a local item, the comment is kept on this server. Comments you may change show **Edit** and **Delete**.
- On a synced item, the comment is posted to the source, and the source's own comments are shown.

Agents can comment too, with the `write_comment` MCP tool.

## Attach files

Drop a file anywhere on an item page, paste it (outside a text field), or use **Add property › File**. Each file can be up to 5 MB.

- Images (PNG, JPEG, GIF, WebP) and PDFs open in the viewer on the page; other files download. NotesMCP decides the type from the file's bytes, not its name, and never shows SVG or HTML inline.
- Attached files are stored in the attachments folder beside the database (`NOTESMCP_ATTACHMENTS_PATH` changes it).
- A synced item's own files from its source are listed with it, and stay at the source.

## Pictures in notes

Write a Markdown image in a note:

```markdown
![Floor plan](https://example.com/plan.png)
![Receipt](attachment:01JABCDEF0123456789)
```

- `attachment:<id>` shows a file attached on this server.
- A picture from another site is fetched by NotesMCP, never by your browser or phone: only public addresses, every redirect checked again, PNG, JPEG, GIF or WebP only, up to 5 MB.
- A picture that cannot load becomes a link to the original.

The server's operator can turn remote pictures off with `NOTESMCP_REMOTE_IMAGES=0`; they then show as links.

## Snooze

Snoozing hides a local item from every list until a time you choose, then brings it back under **Back from snooze** on Today. See [Snooze](planning.md#snooze).

## Archive, restore and delete

**Archive** (on the item page, a row's menu, the bulk bar, or ++e++ on Tasks) hides a local item from every list and search. It stays restorable.

- **Restore**: open the **Archive** page, then **Restore** a row, or pick several and press **Restore**.
- **Delete for good**: on the Archive page, pick items and press **Delete for good…**, or use **Empty archive…** for all of them. You confirm by typing the number of items. Deleted items take their attachments with them and cannot be brought back.
- Archived local items are deleted for good automatically after 90 days. The operator sets this with `NOTESMCP_ARCHIVE_RETENTION_DAYS`; `0` keeps them until you delete them. Settings › Data shows the current rule.

Archiving, snoozing and deleting for good apply to local items only. Change a synced item at its source; when the source deletes it, it leaves NotesMCP on the next sync.

!!! warning "Delete for good needs an admin key"
    Over the API, `POST /api/v1/archive/purge` needs an `admin` key and is never an MCP tool. Emptying the whole archive needs `{"all": true, "confirm": "EMPTY ARCHIVE"}`.

## On the phone

The [phone app](../getting-started/phone.md) works on the same items with the same rules. It shows each item's ref on rows and on the item page, opens a `#123` link in a note even when that item is not saved on the phone, and shows pictures in notes through the server in the same way.

## For AI agents

Agents create and change items through MCP tools: `create_item`, `update_item` (every field above, `null` clears one), `edit_body` (append to, or change one part of, a note), `get_item` (with `view=outline` and `section` for a long note), `gather_context` (what the notes say about a question), `duplicate_item`, `bulk_update_items`, `list_comments`, `write_comment`, `list_item_attachments` and `delete_attachment`. What an agent changes is listed on the [Review](review.md) page. See [MCP tools](../reference/mcp-tools.md) for the full list.
