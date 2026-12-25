# File feeds: Dropbox, Amazon S3, Google Drive

A file feed is a JSON task file in cloud storage that NotesMCP reads on each sync. Use one when another program, script or person maintains a list of tasks and you want them in NotesMCP, read-only. This page describes the file format, the fields each store asks for, and the limits.

NotesMCP never writes to the file. On the connect page these sources are listed under **Imported files**, apart from the services you sign in to.

## How a file feed behaves

- **Read-only.** Every change to a file-feed item is refused with the `read_only` error (for example "Dropbox cannot mark an item done."). Items you create in NotesMCP are local items; the file is never uploaded.
- **The file is the truth.** Each sync applies the whole file: items, projects, tags and dependencies are created or updated to match it, and an item that is gone from the file is deleted from NotesMCP.
- **All or nothing.** The whole file is checked before anything is written. One bad entry fails the sync with a message naming it (for example "malformed blob item #3: due_at is not a timestamp"; entries are counted from 0, so `#3` is the fourth item), and nothing changes.
- **Only when it changed.** NotesMCP asks the store for the file's revision first and downloads it only when the revision differs from the one it last applied.
- **A missing file is not an error on Dropbox and S3.** If the file does not exist yet, the sync succeeds and changes nothing. A Google Drive file must exist; an empty one is read as nothing and changes nothing.
- **Not assigned to anyone.** File-feed items never count as "Assigned to me".
- By default a file feed is synced when its last sync is more than 30 minutes old (`NOTESMCP_BLOB_STALE_SECS`, default `1800`, one value for all three stores). Press **Sync now** on the Sources page to read it at once.

## Size limit

The file may be at most **25 MiB**. A larger file is refused before it is downloaded, and the source card says so. The whole file is downloaded on every change and held in memory, so file feeds suit personal-scale lists (hundreds of items). For larger data use [GitHub](github.md), [Notion](notion.md), [Azure DevOps](azure-devops.md) or [Todoist](todoist.md).

## File format

The file is one JSON object, UTF-8 encoded, with `"version": 1`. Any other version is refused.

```json
{
  "version": 1,
  "projects": [
    {"id": "p1", "name": "Home"},
    {"id": "p2", "name": "Garden", "parent_id": "p1"}
  ],
  "tags": [
    {"id": "t1", "name": "errand"}
  ],
  "items": [
    {
      "id": "1",
      "title": "Buy seeds",
      "body": "Tomatoes and basil",
      "is_task": true,
      "due_at": "2026-03-01T09:00:00+00:00",
      "project_id": "p2",
      "tag_ids": ["t1"]
    },
    {
      "id": "2",
      "title": "Plant seeds",
      "is_task": true,
      "project_id": "p2"
    }
  ],
  "dependencies": [
    {"blocker_id": "1", "blocked_id": "2"}
  ]
}
```

`projects`, `tags`, `items` and `dependencies` may each be left out or `null`; otherwise each must be a list.

### Items

| Field | Type | Required | Meaning |
|---|---|---|---|
| `id` | string or integer | Yes | The item's identity in the file. Keep it stable: a changed `id` is a different item. |
| `title` | string | No | Title. Default empty. |
| `body` | string | No | Body (Markdown). Default empty. |
| `is_task` | boolean | No | `true` for a task, `false` for a note. Default `false`. |
| `done` | boolean | No | Done. Default `false`. |
| `archived` | boolean | No | Archived. Default `false`. |
| `done_at` | timestamp | No | When it was done. |
| `due_at` | timestamp | No | Due date. |
| `snoozed_until` | timestamp | No | Hidden until this time. |
| `created_at` | timestamp | No | Created time. |
| `updated_at` | timestamp | No | Last change time. |
| `project_id` | string | No | The `id` of a project in the file. |
| `tag_ids` | list of strings | No | The `id`s of tags in the file. |

Booleans may also be written as `0` or `1`. Timestamps are ISO 8601 strings such as `2026-03-01T09:00:00+00:00`.

### Projects

| Field | Type | Required | Meaning |
|---|---|---|---|
| `id` | string or integer | Yes | The project's identity in the file. |
| `name` | string | Yes | Name; may not be blank. |
| `parent_id` | string | No | The `id` of another project in the file. Parents may not form a cycle. |
| `archived` | boolean | No | Archived. Default `false`. |
| `created_at`, `updated_at` | timestamp | No | Times. |

### Tags

| Field | Type | Required | Meaning |
|---|---|---|---|
| `id` | string or integer | Yes | The tag's identity in the file. |
| `name` | string | Yes | Name; may not be blank. |

### Dependencies

| Field | Type | Required | Meaning |
|---|---|---|---|
| `blocker_id` | string | Yes | The `id` of the item that blocks. |
| `blocked_id` | string | Yes | The `id` of the item that is blocked. |

Every reference (an item's `project_id` and `tag_ids`, a project's `parent_id`, both ends of a dependency) must name something in the same file, or the sync fails.

## Dropbox

| Field | Setting | Required | What to enter |
|---|---|---|---|
| App key | `NOTESMCP_DROPBOX_APP_KEY` | Yes | Your Dropbox app's key. |
| App secret | `NOTESMCP_DROPBOX_APP_SECRET` | Yes | Your Dropbox app's secret. |
| OAuth refresh token | `NOTESMCP_DROPBOX_REFRESH_TOKEN` | Yes | A refresh token from the app's offline OAuth flow. |
| File path | `NOTESMCP_DROPBOX_PATH` | No | The file's path in Dropbox. Default `/notesmcp.json`. |

1. Create an app at <https://www.dropbox.com/developers/apps> with scoped access.
2. On its **Permissions** tab, turn on `files.content.read` (Dropbox adds `files.metadata.read` with it) and submit.
3. Get a refresh token by running the OAuth authorization flow for your app with `token_access_type=offline`, then exchanging the code for tokens. Copy the `refresh_token`.
4. Enter the four values, or set them (if you set `NOTESMCP_SOURCES`, add `dropbox` to that list):

    ```ini title=".env"
    NOTESMCP_DROPBOX_APP_KEY=YOUR_APP_KEY
    NOTESMCP_DROPBOX_APP_SECRET=YOUR_APP_SECRET
    NOTESMCP_DROPBOX_REFRESH_TOKEN=YOUR_REFRESH_TOKEN
    NOTESMCP_DROPBOX_PATH=/notesmcp.json
    ```

NotesMCP trades the refresh token for short-lived access tokens itself and renews them before they expire.

## Amazon S3

| Field | Setting | Required | What to enter |
|---|---|---|---|
| Bucket name | `NOTESMCP_S3_BUCKET` | Yes | The bucket, for example `example-notes`. |
| Region | `NOTESMCP_S3_REGION` | Yes | The bucket's region, for example `eu-west-1`. |
| Access key ID | `NOTESMCP_S3_ACCESS_KEY_ID` | Yes | An IAM access key ID. |
| Secret access key | `NOTESMCP_S3_SECRET_ACCESS_KEY` | Yes | Its secret. |
| Object key (path) | `NOTESMCP_S3_KEY` | No | The file's key in the bucket. Default `notesmcp.json`. |
| Session token | `NOTESMCP_S3_SESSION_TOKEN` | No | Only for temporary credentials (STS, SSO or an assumed role). |

1. Create an IAM user or role whose policy allows `s3:GetObject` on the object. Add `s3:ListBucket` on the bucket if the file may not exist yet: without it, S3 answers a missing file with "access denied" instead of "not found".
2. Create an access key for it.
3. Enter the values, or set them (if you set `NOTESMCP_SOURCES`, add `s3` to that list):

    ```ini title=".env"
    NOTESMCP_S3_BUCKET=example-notes
    NOTESMCP_S3_REGION=eu-west-1
    NOTESMCP_S3_ACCESS_KEY_ID=YOUR_ACCESS_KEY_ID
    NOTESMCP_S3_SECRET_ACCESS_KEY=YOUR_SECRET_ACCESS_KEY
    NOTESMCP_S3_KEY=notesmcp.json
    ```

Requests are signed with AWS Signature Version 4. The bucket name must be a valid S3 bucket name (lower-case letters, digits, dots and hyphens) and the region a region code; anything else is refused when you save. A bucket name with dots is addressed by path so its TLS certificate matches.

## Google Drive

| Field | Setting | Required | What to enter |
|---|---|---|---|
| OAuth client ID | `NOTESMCP_GDRIVE_CLIENT_ID` | Yes | Your Google OAuth client's ID. |
| OAuth client secret | `NOTESMCP_GDRIVE_CLIENT_SECRET` | Yes | Its secret. |
| OAuth refresh token | `NOTESMCP_GDRIVE_REFRESH_TOKEN` | Yes | A refresh token (offline access) for an account that can read the file. |
| File ID | `NOTESMCP_GDRIVE_FILE_ID` | Yes | The file's ID: the long string in its URL, such as `https://drive.google.com/file/d/FILE_ID/view`. |

1. In the Google Cloud console, enable the Google Drive API for a project and create an OAuth client.
2. Run the OAuth flow for that client with offline access and a Drive scope that can read the file, and copy the refresh token.
3. Copy the file's ID from its URL.
4. Enter the four values, or set them (if you set `NOTESMCP_SOURCES`, add `gdrive` to that list):

    ```ini title=".env"
    NOTESMCP_GDRIVE_CLIENT_ID=YOUR_CLIENT_ID
    NOTESMCP_GDRIVE_CLIENT_SECRET=YOUR_CLIENT_SECRET
    NOTESMCP_GDRIVE_REFRESH_TOKEN=YOUR_REFRESH_TOKEN
    NOTESMCP_GDRIVE_FILE_ID=YOUR_FILE_ID
    ```

NotesMCP exchanges the refresh token for access tokens and renews them. **Test and save** checks that it can open the file, so a wrong file ID or a token without access to it is refused before anything is stored.

## Related pages

- [Sources overview](index.md)
- [Settings reference](../reference/settings.md)
