# Azure DevOps

The Azure DevOps source syncs the work items of one Azure Boards project into NotesMCP and writes your changes back to them. This page is for anyone connecting Azure DevOps: what is synced, the token to create, and what cannot be changed from NotesMCP.

## What is synced

| Azure DevOps | NotesMCP |
|---|---|
| Project (in one organization) | One project, named after the Azure DevOps project |
| Work item (every type) | A task |
| Title | Title |
| Description | Body, converted from HTML to Markdown. Images in it load through this server. |
| State | Done when the state is in the **Completed** category of the project's process; the state name is kept in the item's details |
| Due Date (`Microsoft.VSTS.Scheduling.DueDate`) | Due date |
| Assigned To | Assignee; "Assigned to me" when it matches your UPN (case does not matter) |
| Tags | Tags |
| Area path, iteration path, work item type, reason, priority, severity, story points, original estimate, remaining and completed work | Kept in the item's details |
| Attached files | Attachments, downloaded through this server |
| Discussion comments | Read live from Azure DevOps |
| Parent link | Parent item |
| Predecessor / Successor links | Blocked by / blocks |
| Related and Duplicate links | "Related to" and "duplicates" links |
| Members of the project's teams | The people you can assign and `@`-mention |

Every work item in the project is synced, not only the ones assigned to you. Work items read as `AB#1234` in NotesMCP, the form Azure Boards uses, and you can search for that form.

Attachments and images are fetched through `/api/v1/sources/azure/attachment/{id}`, so your token never reaches a browser or the phone. One file can be up to 25 MiB.

### What you can change from NotesMCP

| Change | What happens in Azure DevOps |
|---|---|
| Mark done | Sets the state to the process's completed state: `Closed` when the process has it, otherwise the first completed state by name |
| Status | Sets the state to the name you give, for example `Active` or `Resolved`. Use this to reopen a work item. |
| Due date | Sets or clears Due Date |
| Assignee | Sets Assigned To; give the person's e-mail address or UPN. Clearing removes the assignee. |
| Tags | Adds or removes tags; others stay. A tag cannot contain `;`. |
| Comment | Adds a discussion comment. A mention is written as an Azure DevOps mention, so the person is notified. |

Not supported: reopening with **Reopen** (set a status instead), changing the description, and creating work items or area paths.

The completed states are read from the **Task** work item type of the project. If NotesMCP cannot find any, it treats `Closed`, `Done`, `Resolved` and `Completed` as done when reading, and marking a task done fails with an error saying no completed state was found.

## Create a token

1. Open `https://dev.azure.com/YOUR_ORG/_usersSettings/tokens` (or **User settings › Personal access tokens** in Azure DevOps).
2. Create a new token for your organization.
3. Under scopes, choose **Work Items: Read & write**.
4. Add **Project and Team: Read** so NotesMCP can list the project's team members for the assignee picker.
5. Create the token and copy it. NotesMCP sends it as HTTP Basic authentication.

## Connect Azure DevOps

| Field | Setting | Required | What to enter |
|---|---|---|---|
| Azure DevOps org | `NOTESMCP_AZURE_ORG` | Yes | The organization name, as in `https://dev.azure.com/YOUR_ORG`. |
| Project name | `NOTESMCP_AZURE_PROJECT` | Yes | The project to sync. |
| Personal Access Token | `NOTESMCP_AZURE_TOKEN` | Yes | The token you created. |
| Your UPN (user@org) | `NOTESMCP_AZURE_UPN` | Yes | The address you sign in to Azure DevOps with. Work items assigned to it count as "Assigned to me". |

=== "In the web dashboard"

    1. Open **Sources**, press **Connect a source**, then press **Connect** next to Azure DevOps. Or open **Settings › Sources** and open the Azure DevOps card.
    2. Fill in the four fields.
    3. Press **Test connection** (or **Test and save** on the card in Settings). NotesMCP checks the token against the project before saving.

=== "As settings"

    ```ini title=".env"
    NOTESMCP_AZURE_ORG=example-org
    NOTESMCP_AZURE_PROJECT=Website
    NOTESMCP_AZURE_TOKEN=YOUR_TOKEN
    NOTESMCP_AZURE_UPN=you@example.com
    ```

    If you set `NOTESMCP_SOURCES`, add `azure` to that list. Restart NotesMCP.

## How syncing works

- The first sync reads every work item of the project, oldest change first. Later syncs read only work items changed since the last one.
- By default Azure DevOps is synced when its last sync is more than 5 minutes old (`NOTESMCP_AZURE_STALE_SECS`, default `300`). 50 requests of the rate limit are kept in reserve (`NOTESMCP_AZURE_RATELIMIT_FLOOR`).
- Large projects fill in over several runs; see [Sync limits](index.md#sync-limits).
- Deleted work items: each complete run reads the project's recycle bin and removes what is in it. About every six hours (or when the recycle bin cannot be read) it lists every work item of the project and removes the ones that are gone, which also catches items deleted from the recycle bin.
- Azure DevOps answers at most 20,000 work items to one query. In a project with more, that full listing is incomplete, so NotesMCP removes nothing and the source card warns that deleted work items were not removed.

## Search and import

When a NotesMCP search finds nothing, it can search work item titles in the project live; a number also matches the work item with that ID. A result can be imported with the `import_item` tool using the work item number. See [Search](../guide/search.md).

## Limits and known gaps

- One organization and one project per server.
- No webhook: Azure DevOps changes arrive on the next sync.
- The description cannot be changed from NotesMCP.
- Reopen is not offered; set the state with a status change instead.
- Reading the recycle bin uses an Azure DevOps preview API, which may need a permission your token lacks. NotesMCP then relies on the six-hourly full listing.

## Related pages

- [Sources overview](index.md)
- [Settings reference](../reference/settings.md)
