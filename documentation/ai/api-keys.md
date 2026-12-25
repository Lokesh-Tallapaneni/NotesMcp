# API keys and scopes

This page is for deciding what each AI tool or app may do with your notes. It covers what a key is, its scope and kind, limiting a key to some projects and actions, creating, revoking and rotating keys, and what to do if you lock yourself out.

## When a key is needed

| Caller | Key needed? |
|---|---|
| A program on this computer (HTTP `/mcp`, `/api/v1`, or a stdio session) | No, unless `NOTESMCP_REQUIRE_AUTH` is on. Without a key an MCP client is a reviewed agent with `write` scope. |
| Anything on another computer or the phone | Yes, for `/api/*`, `/mcp`, `/metrics` and the API description (`/openapi.json`, `/docs`, `/redoc`). |
| A browser signed in to NotesMCP | No; the sign-in stands in for a key on the web dashboard's own calls. |

Give a tool on this computer a key anyway when you want its changes under a name you recognise, a scope other than `write`, its changes applied without review, or limits.

## What a key is

A key looks like `nmcp_<prefix>.<secret>`. The prefix (8 characters) names the key in lists, logs and messages; the whole token is shown once when the key is made and only a hash of it is stored, so a lost key cannot be shown again. Make a new one instead.

A client sends it in a header:

```http
Authorization: Bearer nmcp_<prefix>.<secret>
```

or, for clients that strip `Authorization`:

```http
X-NotesMCP-API-Key: nmcp_<prefix>.<secret>
```

A stdio session takes it in `NOTESMCP_API_KEY` instead (see [Claude Code](claude-code.md#option-b-as-a-stdio-server)).

Every key has a **scope**, a **kind**, an optional **expiry** and, for agent keys, optional **limits**.

## Scope: what a key may do

| Scope | Shown in Settings as | May |
|---|---|---|
| `read` | Read only | Find and read notes and tasks. Changes no notes or tasks; it may read its own messages and mark them read with `ack_messages`. |
| `write` | Read and change | Also add, edit and complete items, comment, and message other agents. |
| `admin` | Everything | Also sync sources, manage sources, keys and settings, and, as a person key, manage the agents NotesMCP runs. An admin key cannot be limited to projects. |

A call that needs more than the key's scope is refused with `403 insufficient_scope`, over REST and MCP alike. For example `sync_sources` needs `admin`, and the settings API (`/api/v1/settings/*`, keys, source credentials) accepts only a signed-in browser or an `admin` key.

## Kind: whose changes they are

| Kind | Shown in Settings as | Changes |
|---|---|---|
| `agent` (default) | An AI tool | Applied at once and listed in Review for you to keep or revert. Shown as "AI" in Activity, and the [Review rules](../guide/review.md#review-rules) apply. |
| `person` | An app I use myself | Applied directly, never reviewed or held by the Review rules, and counted as yours. Scope still applies: a `read` person key cannot write. |

Only a person makes a person key. An agent key, even an `admin` one, gets `403 person_key_required` when it tries to make a person key, make a phone key, disconnect a source, sign out the browsers, change a key's limits, change who can reach NotesMCP (Settings › Network), manage outbound webhooks, turn automations on or off, or manage the agents NotesMCP runs. An `admin` agent key may make agent keys, and revoke agent keys but not person keys. No agent key can change the Review rules.

A key asks `get_current_agent` for its own `scope` and `kind`. That tool is in the Messaging action group, so a key limited to groups without Messaging does not see it.

## Create a key

=== "Settings"

    1. Open Settings › API keys and press **New key**.
    2. **Name**: what the key is for, for example "Claude on my laptop". It is the label you see in Activity and on the Agents page.
    3. **Who uses it?**: **An AI tool** (agent) or **An app I use myself** (person).
    4. **What may it do?**: **Read only**, **Read and change** or **Everything**.
    5. Optionally open **Limit to some projects or actions** (see [Limit a key](#limit-a-key-to-some-projects-and-actions)).
    6. **Expires**: Never, In 30 days, In 90 days or In a year.
    7. Press **Create key**, then **Copy key**. It is shown once.

=== "Connect an AI tool"

    Settings › MCP server › **Connect an AI tool** › **Another computer** makes a key for one tool and puts it in that tool's setup text. The key has `write` scope and a label naming the tool, such as "Claude Code (connected from Settings)". **Apply its changes without review** makes it a person key; **Limit to some projects or actions** limits an agent key.

    Making a key for the same tool again does not pile up keys. If the tool's key is already in use, NotesMCP shows it and offers **Replace the key** instead of making another; a key that was never used is replaced at once.

=== "Command line"

    Run on the computer that holds the database; no server is needed:

    ```bash
    notesmcp --mint-key "Claude on my laptop" --scope read --kind agent --expires-days 30
    ```

    It prints the key once and exits. `--scope` is `read`, `write` (default) or `admin`; `--kind` is `agent` (default) or `person`; `--expires-days` is at least 1. Limits are set in Settings afterwards.

=== "REST API"

    With an `admin` key or a signed-in browser:

    ```bash
    curl -X POST https://notes.example.com/api/v1/api-keys \
      -H "Authorization: Bearer YOUR_ADMIN_TOKEN" \
      -H "Content-Type: application/json" \
      -d '{"label": "Report bot", "scope": "read", "kind": "agent", "expires_days": 90}'
    ```

    The answer carries `token` once. `projects` and `action_groups` set limits (below). The key routes are HTTP only, never MCP tools.

## Limit a key to some projects and actions

An agent key with `read` or `write` scope can be limited. Person keys and `admin` keys cannot.

### Projects

Add one or more projects, each with **Read** or **Read and change**. A project covers its sub-projects, including ones made later. With no project listed, the key reaches every project. A `read` key cannot be given **Read and change**.

To a limited key, everything outside its projects looks missing: items, projects and records answer as not found, and server-wide tools and routes (sources, sync, settings, export, saved views, automations, the agents NotesMCP runs) are hidden from its tool list and answer as not found. When a key can change exactly one project, a new item it creates without naming a project goes there.

### Action groups

Tick **Only some actions** and choose the groups the key may use. **Read** is always on. A tool outside the chosen groups is missing from the key's MCP tool list and refused over REST with `403 action_not_allowed`.

| Group | Covers |
|---|---|
| Read | Finding and reading items, projects, records, comments, links, attachments, activity and Review. |
| Create and edit tasks and notes | Creating and editing items, projects, tags and links, project updates and people, and uploading attachments. |
| Complete and reopen | Completing and reopening items (alone or in bulk). |
| Comments | Writing, editing, deleting and restoring comments. |
| Records data | Writing records, bulk record changes, and linking records. |
| Record schemas | Creating, changing and archiving record types. |
| Archive and delete | Archiving items, projects and records, and deleting records, tags and attachments. |
| Messaging | Registering and messaging other agents. |

Some actions are an argument of a tool rather than a tool: completing or archiving through `update_item`, archiving through `update_project` or `write_record`. A key without that group cannot make that call.

`get_agent_context` returns the key's `limits`, so an agent knows what it can reach.

### Change a key's limits

In Settings › API keys, open the key's actions menu and choose **Edit limits**, then **Save limits**. The key keeps its token and its next call uses the new limits. Over REST this is `PATCH /api/v1/api-keys/{prefix}/fence` with `projects` and `action_groups`. Only a person changes limits.

!!! warning "Limits need keys on this computer too"
    A program on this computer may connect without a key and then reaches everything. While a limited key is in use and `NOTESMCP_REQUIRE_AUTH` is off, Settings › API keys says so. Set `NOTESMCP_REQUIRE_AUTH=1` when limits must hold for local agents (see [below](#calls-from-this-computer)).

## Revoke a key

1. Open Settings › API keys.
2. Open the key's actions menu and choose **Revoke…**.
3. Type the key's name to confirm and press **Revoke key**.

Its next call fails straight away with `401 invalid_api_key`, over HTTP and in a running stdio session. This cannot be undone. Revoked and expired keys move behind **Show revoked** (or **Show revoked and expired**) under the table.

Any key can end itself with `DELETE /api/v1/api-keys/current`; the phone app does this when it signs out. An admin key revokes another with `DELETE /api/v1/api-keys/{prefix}`.

## Rotate a key

Rotate a key before it expires, or when you want to replace it. The steps below keep the tool connected while you switch.

!!! warning "A leaked key or a lost device"
    Do not use the steps below: they leave the old key working until the new one is in place. [Revoke](#revoke-a-key) the old key first, then make a new one and put it in the tool. With the old key revoked, **Make a key for ...** makes a new key instead of offering to replace it.

=== "A key made with Connect an AI tool"

    1. Open Settings › MCP server › Connect an AI tool › **Another computer**, press the tool, then **Make a key for ...**.
    2. NotesMCP shows the key in use instead of making another. Press **Replace the key…**, then **Replace key**.
    3. Paste the new setup text into the tool.

    The old key keeps working until the tool first connects with the new one, then stops, so the tool is never cut off in between.

=== "Any other key"

    1. Make a new key with the same scope, kind and limits (Settings › API keys › **New key**).
    2. Put the new key in the client and check that it connects (Settings › API keys shows **Last used**).
    3. Revoke the old key.

## Who changed what

Every change records the label of the key that made it and the request id. The Activity page names who made each change, `get_item` returns `last_changed`, Settings › API keys shows when each key was last used, and the Agents page lists the connected keys with their last activity. This is why one key per tool, with a clear name, pays off.

## Calls from this computer

By default NotesMCP trusts programs on the computer it runs on: a call from `127.0.0.1` or `::1` without a key is accepted. A keyless call to `/api/v1` counts as you, except the settings and key routes, which need a sign-in or an `admin` key; a keyless MCP call counts as a reviewed agent. A web page in your browser cannot use this trust: keyless calls whose host name is not `localhost`, `127.0.0.1`, `::1` or a name listed in `NOTESMCP_ALLOWED_HOSTS`, and cross-site writes, are refused with `403 browser_request_refused`.

Set `NOTESMCP_REQUIRE_AUTH=1` (or `require_auth = true` in `config.toml`) to end that trust:

- every `/api`, `/mcp`, `/metrics` and API description call needs a key, from this computer too;
- a stdio session without `NOTESMCP_API_KEY` refuses to start;
- a browser signed in to NotesMCP keeps working.

While agents that NotesMCP runs itself exist, keyless `/api` calls from this computer need a sign-in anyway, because those agents can run commands here. See [Agent permissions](../agents/permissions.md).

## If you lock yourself out

| Problem | Way back in |
|---|---|
| A key is lost | Make a new one; the old one cannot be shown again. Revoke it if it may be in someone else's hands. |
| No key works from another computer | On the server, make a key with `notesmcp --mint-key LABEL`, or use the web dashboard on the server itself. |
| The sign-in password is forgotten | Run `notesmcp --reset-password` on the server; the master key signs in again. |
| The address or website allow-lists (Settings › Sign-in › Limit by website or address) shut you out | Start the server once with `NOTESMCP_DISABLE_GATING=1`, fix the lists, then start it again without it. |

!!! danger "`NOTESMCP_DISABLE_GATING` is an escape hatch, not a setting"
    It turns off the address and website allow-lists and the sign-in check on pages for as long as it is set. The API-key check on `/api` and `/mcp` still applies. It is read from the process environment only: in `.env` or `config.toml` it stops startup with a message saying so. Use it on the server's own computer, never on a server reachable from the internet, and remove it as soon as you are back in.

## Related pages

- [Network access](../deploy/network.md): opening NotesMCP to your home network or the internet.
- [Security](../deploy/security.md): the full security model.
- [Settings reference](../reference/settings.md): every `NOTESMCP_*` setting.
- [Error reference](../reference/errors.md): `insufficient_scope`, `action_not_allowed`, `person_key_required` and the rest.
