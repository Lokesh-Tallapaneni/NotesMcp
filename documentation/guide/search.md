# Search and saved views

NotesMCP has one search syntax, used by the Search page and the `search_items` MCP tool, so the same query finds the same items in both. The command palette (++ctrl+k++) is for jumping: it lists up to 15 items matching plain words, but for `#urgent` it lists matching tags and for `project:Billing` matching projects, not the items. Its last entry, **See all results for “…”**, opens the Search page with every match. This page lists the syntax, explains how results are ranked and what the Search page shows, and covers saved views on the Tasks page.

## Search

Press ++ctrl+k++ on any page, or **Search or jump** in the sidebar, to search from the command palette. The full **Search** page is at `/search?q=…`; on a phone, the search icon in the header opens it.

Plain words find items whose title, text, tags, project, ids or provider details contain them. Every word must match. Write `a OR b` to accept either word and `NOT c` to leave a word out. Words match their other forms, so "running" finds "run".

Add filters to narrow the search. A query made only of filters lists every match, newest first.

```text
login page source:github project:"Billing" #urgent is:open assignee:me type:Bug due:overdue
```

### Filters

| Filter | Finds |
|---|---|
| `#urgent` or `tag:urgent` | Items with that tag. Repeat it to require several tags. A tag made only of digits is written `tag:123` |
| `#123` | The item with that number |
| `repo#42`, `AB#1234` | The item with that source ref: GitHub issue 42 in a repository named `repo`, Azure DevOps work item 1234 |
| `project:Billing` | Items in that project. Quote a name with spaces: `project:"Garden plans"` |
| `source:github` | Items from that source. The name must be an enabled source |
| `is:open` / `is:done` | Open or done items |
| `is:task` / `is:note` | Tasks or notes |
| `is:overdue` | Tasks whose due day has passed |
| `is:blocked` | Tasks waiting on another item |
| `is:doing` | Items tagged `doing` |
| `is:snoozed` | Items snoozed right now |
| `is:stale` | Open tasks not changed in 14 days |
| `is:archived` | Archived items only |
| `due:today` | Due today |
| `due:week` | Due today or in the next 6 days |
| `due:overdue` | Overdue |
| `due:none` | No due date |
| `assignee:me` / `assignee:Sam` | Assigned to you, or to that person |
| `mention:Sam` | Items that mention that person (`mention:@Sam` works too) |
| `type:Bug` | The provider's item type, such as an Azure DevOps work item type |
| `state:Active` | The provider's state |

`done:yes` / `done:no` and `assigned:me` also work, as older spellings of `is:done` / `is:open` and `assignee:me`.

!!! tip "Mistakes are reported, not ignored"
    A filter with a value NotesMCP does not know, such as `is:overdeu`, is an error that names the choices and, when one is close, suggests it ("did you mean 'overdue'?"). So are filters that cannot both hold, such as `is:open is:done`, `is:task is:note`, `is:done is:stale` and `is:note is:stale`. A `word:` that is not a filter at all stays part of the text.

### What is searched and how results are ranked

The index covers each item's title, text, ids (`1117`, `#501`, `acme/web#501`), tags, project name and the provider's state, type and assignee.

- An exact id or title match comes first.
- Open and recently changed items rank higher.
- Each result shows a snippet with the matching words marked.
- Archived items, items in archived projects and snoozed items are left out. `is:archived` finds archived items and `is:snoozed` snoozed ones, and an archived item that is still snoozed needs both, `is:archived is:snoozed`; no filter finds an item that is not archived itself but sits in an archived project, so restore the project to search it. When a search finds nothing, it says how many such hidden matches exist.
- When nothing matches and a word looks misspelled, the page offers **Did you mean …?** with the number of results that spelling finds.

### Searching your sources directly

When nothing stored in NotesMCP matches, search also asks the connected sources: GitHub issue search, Azure DevOps titles, Todoist's search filter (open tasks only) and Notion page search within your database. Each source gets at most 2.5 seconds, and a source close to its rate limit is skipped.

What they find is listed under **Not synced yet**: items that match but sit in something you do not sync. Press **Import** to bring one in as a normal item.

The `search_items` tool controls this with `remote`: `auto` (the default) asks the sources only when nothing here matches, `always` asks every time, `off` never asks.

### The Search page

Results are grouped, with tabs that count each group:

| Tab | Shows |
|---|---|
| Everything | The top result, then tasks and notes, then records |
| Tasks / Notes | Only tasks, or only notes |
| Not synced | What the sources found that is not in NotesMCP yet |
| Records | Matching [records](records.md) |

**Sort** orders the results by **Best match**, **Recently edited** or **Due date**. **Show more** loads the next 50 results.

Below the count, the page names any source that is behind or failing, since its results may be incomplete.

## Search inside the Tasks page

The **Search tasks** box on the Tasks page searches on the server as you type: titles, `#tag`, project or assignee. It combines with the page's tab and filters.

## Saved views

A saved view keeps a page's current choices under a name, so you can come back to them with one click. Saved views exist on the **Tasks** page and on each record type's table.

### Save a Tasks view

1. On **Tasks**, set the view up:
    - the tab: **All open**, **Overdue**, **Due today**, **Waiting** or **No due date**;
    - **Filter**: **Assigned to me**, **Show done**, and the source;
    - **Display**: **Group by** (Project, Status, Source, Due, None), **Show as** (List or Board) and **Order** (Default, Due date, Priority, Title);
    - the **Search tasks** text.
2. Press **Save view**.
3. Give it a name (up to 60 characters) and press **Save view**.

The view appears as a tab on the Tasks page. Double-click it or press ++f2++ to rename it; press ++delete++ to remove it (the toast offers **Undo**).

Each page keeps up to 30 saved views. Saved views are part of the [export](export.md).

### Save a record table view

On a record type's table, set the sort, filters, columns, search and layout, then open **Display** and press **Save current view…**. See [Records](records.md#find-sort-and-filter-records).

## For AI agents

- `search_items` takes `q` (the query above), `source`, `sort` (`best`, `updated` or `due`), `remote` and a `cursor` for the next page.
- `find_items` lists items by structured filters (project, tags, done, due range, assigned to me and more) and is the tool for any list that is not a word search.
- `find_records` searches records; see [Records](records.md).
