# Projects and tags

Projects group items into a tree ("Work › API"); tags cut across projects. This page shows how to create and arrange projects, set a target date, post status updates, archive and restore a project, manage tags, and link items as parents and blockers.

## Projects

### Create a project

1. Open **Projects** and press **New project** (on a phone, the **+** button there is New project).
2. Type a name.
3. Optional: under **Inside**, pick a parent project to make this a sub-project.
4. Press **Create**.

Two active projects under the same parent never share a name; NotesMCP refuses the second one. Different parents may each have a project with the same name, which is why every picker names a project by its **path**, such as "Data › API".

Projects you create here are local. A synced source brings its own projects (a GitHub repository, a Notion database, a Todoist project), which you change at the source.

### Rename or move a project

Open a project's actions menu (**⋯**), on its row on the Projects page or on its own page:

- **Rename…** gives it a new name.
- **Move…** puts it **Into** another project, or back at the top level.

### Star a project

Press the star beside a project on the Projects page. Starred projects are listed in the sidebar and in the phone's Menu, in the order you starred them. A star is your own mark; it does not change the project.

### The project page

A project page has two tabs:

- **Tasks**: the open tasks, an **Add task** box, and beside them what is blocking the most, the project's **People** (local projects only) and its notes. **Open tree** and **Open map** show the project's items in the [Tree and Map](#parents-and-dependencies).
- **Overview**: **Where it stands**, with a **Burn-up** chart (weekly, the last 4 weeks), the target date and the status updates.

### Set a target date

1. On the project's **Overview** tab, press **Set target** (it reads **Change target** once a target is set).
2. Pick a date, or clear the target.

An agent or API caller can also send a target in words, such as "end of next month" (`update_project` with `target`).

### Post a status update

1. On the **Overview** tab, press **Post update**.
2. Under **What changed**, write the update (Markdown, up to 2,000 characters).
3. Under **Mark the project**, choose **On track**, **At risk**, **Off track**, or **Leave as is**.
4. Press **Post update**.

Updates are listed newest first under **Updates**.

When no update has marked the project, NotesMCP works out its health from the tasks:

| Health | When |
|---|---|
| Off track | Two or more overdue tasks that are at least a quarter of the open tasks, or two or more overdue with one more than a week late |
| At risk | Any other overdue or blocked work |
| On track | Nothing overdue or blocked |

A health you post wins over the worked-out one.

### Archive and restore a project

1. Open the project's actions menu and choose **Archive…**.
2. The dialog names the project and how many open tasks it has. Press **Archive**.

Its tasks and notes stay but are hidden from every list until you restore it. To restore one:

1. Open **Projects** and switch to the **Archived** tab.
2. Press **Restore** on the row. The toast offers **Undo**.

Restoring brings back that one project, not its archived sub-projects. A project whose parent is still archived comes back at the top level. A restore is refused while an active sibling has the same name.

Only local projects can be archived.

### People on a project

The assignee picker and the `@` suggestions list a project's people.

- A synced project's people come from its source and are refreshed on every sync.
- A local project keeps its own list: in **People** on the project page, type a name and press **Add person**; **Remove** takes someone off.

See [Assign a task and mention people](tasks-notes.md#assign-a-task-and-mention-people).

## Tags

Add a tag by writing `#name` in the capture box, from the bulk bar on Tasks (**Tag…**), or in an item's tags. A tag that does not exist yet is created.

The **Tags** page lists every tag with how many items carry it:

- **Filter tags** narrows the list.
- The **New tag** form creates an unused tag.
- Each tag's actions menu has **Rename**, **Merge into…** and **Delete**:
    - **Rename** gives the tag a new name. A name another tag already has merges the two: the items move to the remaining tag and the old one is gone.
    - **Merge into…** moves the tag's items to a tag you pick.
    - **Delete** removes the tag from every item.
- Every one of these changes is logged, and its toast offers **Undo**, so none of them asks first.
- Tags no item uses are listed so you can delete them.

Tags on synced items belong to their source (GitHub labels, for example); renaming or deleting them here is refused, so change them at the source.

To list items with a tag, search for `#name` or `tag:name`. The address `/tag/name` opens that search.

## Parents and dependencies

Items can be linked in two ways:

- **Parent and child.** Every item has at most one parent. Set it on the item page or with `update_item` and `parent_id`.
- **Blocks.** One item blocks another until it is done. A blocked task reads as waiting, and its row says what it waits on.

Sources sync their own links: Azure DevOps parents and predecessor links, GitHub sub-issues and issue dependencies, Todoist sub-tasks, and Notion relation properties. Links a source creates are replaced on every sync; links you add yourself are kept. A parent or blocker outside what you sync shows as a faded placeholder that links to the source.

Two pages draw the links:

- **Tree**: a collapsible outline of parents and children with progress rolled up. Arrow keys move through it.
- **Map**: parents as boxes and arrows from blocker to blocked. Click an item to trace what it is waiting on.

Agents link items with the `create_link`, `delete_link` and `list_links` MCP tools.

## For AI agents

Projects and tags have MCP tools too: `list_projects`, `create_project`, `update_project` (name, parent, target, archived), `list_project_people`, `list_project_updates`, `post_project_update`, `list_tags`, `update_tag` and `delete_tag`; giving an item a new tag name creates the tag. A change an agent makes is listed on the [Review](review.md) page, and the "Hold deletes and archives by agents" rule can refuse its project archives.
