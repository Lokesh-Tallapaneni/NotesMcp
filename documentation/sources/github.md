# GitHub

The GitHub source syncs the issues of the repositories you choose into NotesMCP and writes your changes back to them. This page is for anyone connecting GitHub: it lists what is synced, the credentials to create, and how to set up the optional webhook.

## What is synced

| GitHub | NotesMCP |
|---|---|
| Repository | A project named `owner/repo` |
| Issue | A task. Pull requests are skipped. |
| Issue title and body | Title and body |
| Open / closed | Not done / done; the close time becomes the completion time |
| Close reason (`completed`, `not_planned`) | Kept in the item's details |
| Labels | Tags |
| Assignees | "Assigned to me" when your username is among them |
| Milestone, author | Kept in the item's details |
| Comments | Read live from GitHub |
| Sub-issue parent | Parent item |
| Issue dependencies (blocked by, blocking) | Blocked-by relationships |
| "closes #12", "fixes owner/repo#3" in the body | An "implements" link, when the other issue is in a repository NotesMCP reads |
| Repository assignees | The people you can assign and `@`-mention |

Every issue of each repository is synced, open and closed, not only the ones assigned to you. Issues read as `repo#42` in NotesMCP, and you can search for that form.

### What you can change from NotesMCP

| Change | What happens on GitHub |
|---|---|
| Mark done / reopen | The issue is closed / reopened |
| Status | `completed` or `not_planned` closes the issue with that reason; `reopened` reopens it. Other values are refused. |
| Body | The issue body is replaced. A mention is written as GitHub's own `@login`, so GitHub notifies that person. |
| Assignee | The person is added and other assignees stay. Clearing the assignee removes all of them. |
| Labels | Added or removed one at a time; other labels stay |
| Comment | Posted as a comment on the issue |

GitHub issues have no due date, so a due-date change is refused. Issues are not created, retitled or moved to another repository from NotesMCP.

## Before you start

You need:

- A GitHub account that can see the repositories.
- A personal access token (below).
- The list of owners or repositories to read.

## Create a token

=== "Fine-grained token (recommended)"

    1. Open <https://github.com/settings/personal-access-tokens> and choose to generate a new fine-grained token.
    2. Under **Repository access**, choose the repositories NotesMCP should read (or all repositories of the owner).
    3. Under **Repository permissions**, set **Issues** to **Read and write**. **Metadata: Read** is included.
    4. Generate the token and copy it.

    To read an organization's repositories, the token's resource owner must be that organization, and the organization may need to approve it.

=== "Classic token"

    1. Open <https://github.com/settings/tokens> and generate a new classic token.
    2. Tick the `repo` scope (or `public_repo` if you only read public repositories).
    3. Generate the token and copy it.

    A classic token with `repo` can reach every repository you can, which is more than NotesMCP needs.

If you only want to read and never write back, a token with **Issues: Read-only** works for syncing; writes are then refused by GitHub.

## Connect GitHub

The source asks for these fields:

| Field | Setting | Required | What to enter |
|---|---|---|---|
| Personal Access Token | `NOTESMCP_GITHUB_TOKEN` | Yes | The token you created. |
| GitHub username | `NOTESMCP_GITHUB_LOGIN` | Yes | Your GitHub username. Issues assigned to it count as "Assigned to me". |
| Owners/orgs (comma list) | `NOTESMCP_GITHUB_OWNERS` | Yes | A comma-separated list of `owner` or `owner/repo` entries (see below). |
| Webhook secret | `NOTESMCP_GITHUB_WEBHOOK_SECRET` | No | Only for the [webhook](#push-updates-with-a-webhook). |

How an owner entry expands:

| Entry | Repositories read |
|---|---|
| `owner/repo` | That repository only |
| Your own username | Every repository you own, private ones included when the token can see them |
| An organization | Every repository of the organization the token can see |
| Another user | That user's public repositories |

=== "In the web dashboard"

    1. Open **Sources**, press **Connect a source**, then press **Connect** next to GitHub. Or open **Settings › Sources** and open the GitHub card.
    2. Fill in the fields above.
    3. Press **Test connection** (or **Test and save** on the card in Settings). NotesMCP checks the token and then that every owner or repository in your list is visible to it; an entry it cannot see is named in the error.

=== "As settings"

    ```ini title=".env"
    NOTESMCP_GITHUB_TOKEN=YOUR_TOKEN
    NOTESMCP_GITHUB_LOGIN=your-username
    NOTESMCP_GITHUB_OWNERS=example-org,your-username/notes-repo
    ```

    If you set `NOTESMCP_SOURCES`, add `github` to that list. Restart NotesMCP.

## How syncing works

- The first sync reads every issue of each repository, oldest change first. Later syncs ask only for issues changed since the last one.
- By default GitHub is synced when its last sync is more than 10 minutes old (`NOTESMCP_GITHUB_STALE_SECS`, default `600`). See [How syncing works](index.md#how-syncing-works).
- Large repositories fill in over several runs; see [Sync limits](index.md#sync-limits).
- One repository that fails does not stop the others. The run is reported as partial and the card names the repositories that failed.
- When you remove an owner or repository from your list, its issues are removed from NotesMCP on the next complete sync.
- About every six hours a complete sync lists every issue to find ones GitHub no longer has (deleted, transferred, or in a renamed repository) and removes them.
- 50 requests of GitHub's rate limit are kept in reserve (`NOTESMCP_GITHUB_RATELIMIT_FLOOR`).

## Search and import

When a NotesMCP search finds nothing, it can ask GitHub's issue search live, limited to the owners and repositories in your list (GitHub allows 30 searches a minute). A result can be imported with the `import_item` tool using the form `owner/repo#number`, for example `example-org/site#42`. Pull requests and repositories outside your list are refused. See [Search](../guide/search.md).

## Push updates with a webhook

Without a webhook, GitHub changes reach NotesMCP on the next background sync. With one, GitHub tells NotesMCP about each issue change and NotesMCP syncs at once.

GitHub must be able to reach your server over HTTPS, for example `https://notes.example.com`. See [Network and remote access](../deploy/network.md).

1. Make a random secret, for example:

    ```bash
    python -c "import secrets; print(secrets.token_hex(32))"
    ```

2. Save it in NotesMCP as **Webhook secret** on the GitHub card under **Settings › Sources**, or set `NOTESMCP_GITHUB_WEBHOOK_SECRET`.
3. In the repository (or organization) on GitHub, open **Settings › Webhooks** and add a webhook:

    | GitHub field | Value |
    |---|---|
    | Payload URL | `https://notes.example.com/webhooks/github` |
    | Content type | `application/json` |
    | Secret | The same secret |
    | Events | Let me select individual events: **Issues** |

4. Save. GitHub sends a `ping` first; NotesMCP accepts it and does nothing else.

What NotesMCP does with a delivery:

- Every delivery is checked against the secret (HMAC-SHA256 of the body, in the `X-Hub-Signature-256` header). A delivery with a wrong signature is refused with `400 webhook_rejected`.
- Without a saved secret, every delivery is refused with `503 webhook_secret_required`. The webhook only works once the secret is set.
- An `issues` event starts a sync of GitHub. An issue that was deleted or transferred is removed from NotesMCP at once.
- Other events, pull request events included, are accepted and ignored.
- A delivery seen before is acknowledged and not processed again. Delivery ids and body hashes are remembered for 7 days, across restarts, so a captured delivery sent again, even under a new delivery id, is ignored.
- A body over 1 MiB is refused with `413 webhook_too_large`. The endpoint accepts up to 120 requests a minute per client.
- The webhook path is outside `/api/v1` and does not need an API key; the signature is the check.

## Limits and known gaps

- Only issues are synced. Pull requests, discussions and projects (the GitHub Projects boards) are not.
- No due dates: GitHub issues have none.
- Issues cannot be created, retitled or moved from NotesMCP.
- A reference such as "closes other-org/repo#3" to a repository outside your list stays as text in the body.

## Related pages

- [Sources overview](index.md)
- [Review rules](../guide/review.md#review-rules): by default an agent's edit to a synced item is refused
- [Settings reference](../reference/settings.md)
