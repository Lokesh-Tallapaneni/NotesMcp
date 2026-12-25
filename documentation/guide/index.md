# Using NotesMCP

This section covers everyday work in the NotesMCP web dashboard: capturing and finishing tasks, writing notes, organising projects, planning your day, finding things, and checking what your AI agents changed. Read it once you have NotesMCP running and want to know how a feature works.

If you have not installed NotesMCP yet, start with [Getting started](../getting-started/index.md).

## The pages

The sidebar (on a phone, the bottom bar and its Menu) lists these pages. A page that needs you, such as Inbox, Review or Today, carries a count badge.

| Page | What it is for | Read more |
|---|---|---|
| Today | Tasks due today or overdue, tasks planned for today and this evening, tasks back from snooze, pinned notes | [Planning your day](planning.md) |
| Inbox | Open tasks with no project and no due date, waiting for a place | [Planning your day](planning.md#the-inbox) |
| Review | Changes your AI agents made, for you to keep or revert | [Reviewing agent changes](review.md) |
| Tasks | Every open task, with views, filters, grouping, saved views and bulk actions | [Tasks and notes](tasks-notes.md) |
| Notes | Your notes, with pinned notes at the top | [Tasks and notes](tasks-notes.md) |
| Upcoming | Due dates as an agenda, a week or a month | [Planning your day](planning.md#upcoming) |
| Projects | Your projects and sub-projects, active or archived | [Projects and tags](projects-tags.md) |
| Records | Typed records (contacts, deals, anything with fields) kept per project | [Records](records.md) |
| Tree | An outline of parent and child items with progress | [Projects and tags](projects-tags.md#parents-and-dependencies) |
| Map | Parents and blockers drawn as a graph | [Projects and tags](projects-tags.md#parents-and-dependencies) |
| Insights | The week's figures, project progress and charts | |
| Tags | Every tag, with rename, merge and delete | [Projects and tags](projects-tags.md#tags) |
| Activity | What changed, who changed it, and what was refused | [Reviewing agent changes](review.md#see-what-was-refused) |
| Agents | Conversations with your agents, connected keys and review rules | [Agents](../agents/index.md) |
| Sources | The services and files NotesMCP syncs from | [Sources](../sources/index.md) |
| Archive | Archived items, to restore or delete for good | [Tasks and notes](tasks-notes.md#archive-restore-and-delete) |
| Settings | Your account, connections, security and data | [Export and your data](export.md) |

## Moving around

- Press ++ctrl+k++ (++cmd+k++ on a Mac) on any page to open the command palette: search, jump to a page, or run an action.
- Press ++c++ on any page to capture a new task or note.
- Press ++"?"++ to see every keyboard shortcut. Shortcuts work only when the cursor is not in a text field, and every action also has a visible button.

| Key | Action | Where |
|---|---|---|
| ++ctrl+k++ | Search or jump | Every page |
| ++c++ | Capture a new task or note | Every page |
| ++j++ / ++k++ | Move down / up the list | Every list |
| ++x++ | Complete the focused task | Today, Inbox, Tasks, a project |
| ++shift+x++ | Select for bulk actions | Tasks |
| ++x++ | Pick a record; with ++shift++, every row up to it | Records |
| ++e++ | Archive | Tasks |
| ++h++ | Snooze the focused task | Tasks |
| Right click | Actions for a task | Tasks |
| ++space++ | Peek without leaving the list | Tasks |
| ++enter++ | Open | Every list, the palette |
| ++d++ | Set the due date of the focused task | Upcoming, Inbox |
| ++t++ / ++s++ | Due today, or snooze for 3 months | Inbox |
| ++m++ | Move the focused task to a project | Inbox |
| ++a++ / ++r++ | Keep / Revert the focused change | Review |
| ++"["++ ++"]"++ or ++k++ ++j++ | Previous / next in the list you came from | Item and record pages |
| ++z++ | Undo, while its message shows | Every page |
| ++esc++ | Close a dialog or the palette | Every page |

## Local and synced items

Everything you create in NotesMCP is a *local* item, kept in NotesMCP's own database. Items from GitHub, Todoist, Notion, Azure DevOps and file feeds are *synced*: NotesMCP reads them into the same lists and writes your changes back to the source where the source allows it. Some actions, such as archiving, snoozing and permanent delete, apply only to local items. [Local notes](../sources/local.md) has the full comparison.

## In this section

- [Tasks and notes](tasks-notes.md): create, edit, complete, repeat, assign, comment, attach files, archive.
- [Projects and tags](projects-tags.md): project paths, targets, status updates, archiving, tags.
- [Planning your day](planning.md): Today, Inbox, Upcoming, plans, snooze, closing the day.
- [Search and saved views](search.md): the query syntax and saving a Tasks view.
- [Reviewing agent changes](review.md): Keep, Revert and the rules for agents.
- [Records](records.md): record types and records.
- [Automations](automations.md): send a message to Telegram, Slack and others when something happens.
- [Outbound webhooks](webhooks.md): send signed change events to another program.
- [Export and your data](export.md): download everything, and how long NotesMCP keeps what.
