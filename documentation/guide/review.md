# Reviewing agent changes

When an AI agent changes your notes, NotesMCP applies the change at once and lists it on the **Review** page, where you keep it or revert it. This page explains what lands in Review, how to keep and revert changes, who may review, and the rules that hold some agent changes back.

## What lands in Review

A change is an *agent change* when it is made with an agent key, which is the default kind of API key. An MCP client on this computer that sends no key is also treated as an agent. Changes made with a person key, from the web dashboard or by a sync are never listed in Review. See [API keys](../ai/api-keys.md) for key kinds.

NotesMCP's review mode is **Apply, let me check**: an agent's change takes effect right away, and Review lists it until you decide. Nothing waits to be applied.

The Review badge in the sidebar counts the changes waiting.

## Keep or revert a change

Open **Review**. Changes are grouped into one card per run of an agent's changes, with the agent's name and when it acted. Each change shows what happened in plain sentences: a new title or text as the words themselves (what was removed and what was added), and other fields as sentences such as "Planned for tomorrow".

For each change:

- **Keep** accepts it. It stays as it is and leaves Review.
- **Revert** restores the values the change replaced. If the item has changed again since, the revert is refused and the error says so, rather than overwriting the newer change.

A card with several changes also has **Keep these N** and **Revert these N**. Reverting several asks first.

Every Keep and Revert shows a toast ("Kept: Pay rent") with **Undo**, which puts the change back in Review (a reverted change is applied again).

Keyboard: ++j++ / ++k++ move, ++a++ keep, ++r++ revert, ++enter++ open the item.

### Keep everything

**Keep N changes** at the top of the page keeps every change waiting. It keeps only changes up to the newest one the page showed you, so a change an agent makes while you read stays for review. Its toast offers **Undo** too.

### Also waiting for you

Below the list, **Also waiting for you** links to agent messages or questions waiting in Agents and to sources that need attention. They are not counted in Review's badge.

## Who may review

| Reviewer | May keep and revert | May keep all at once |
|---|---|---|
| You, in the web dashboard or the phone app | Yes | Yes |
| A person key | Yes | Yes |
| An agent key with `admin` scope | Yes, but not its own changes | No |
| Any other agent key | No (`review_not_allowed`) | No |

## Review rules

Rules decide which agent changes are refused outright. They are on the **Agents** page under **Review rules** (on the **Manage** tab once you have agent chats; without chats the page has no tabs). Only a person changes them; an agent key is refused, even an admin one.

| Rule | Default | What it does |
|---|---|---|
| Hold agent edits to synced items | On | Refuses an agent's edit to an item from GitHub, Todoist, Notion or Azure DevOps. Creating items is not affected |
| Hold deletes and archives by agents | Off | Refuses an agent's archive of an item, project, record or record type, and its deletes of tags and records |
| Let agents create local notes freely | On | When turned off, refuses an agent creating a local note |
| Keep agent changes without review | Off | When turned on, agent changes apply and stay in History with who made them, but skip Review. A hold rule still refuses what it holds |

A refused change returns an error to the agent that names the rule:

```text
held by your rule: Hold agent edits to synced items. Make this change yourself or switch the rule off.
```

Over the API, list the rules with `GET /api/v1/agent-rules` and switch one with a person's `admin` key:

```http
PATCH /api/v1/agent-rules/hold_synced_edits
Content-Type: application/json

{"enabled": false}
```

The rule names are `hold_synced_edits`, `hold_deletes`, `agents_create_notes` and `accept_agent_changes`.

## See what was refused

Every refused change is logged. Open **Activity** and filter by the kind of change to see refusals, with which agent tried what. An item's own history shows them too.

## Review over the API

| Call | What it does |
|---|---|
| `GET /api/v1/changes?review=pending` | The changes waiting for review (also the `list_activity` MCP tool) |
| `POST /api/v1/changes/{id}/accept` | Keep one change |
| `POST /api/v1/changes/{id}/revert` | Revert one change |
| `POST /api/v1/changes/{id}/restore` | Undo a keep or revert: the change is listed in Review again |
| `POST /api/v1/changes/accept-all` | Keep every waiting change; send `{"up_to_id": N}`, the newest change you saw. People only |

## On the phone

The [phone app](../getting-started/phone.md) has the same Review list with **Keep** and **Revert**, the same "Also waiting for you" lines, and the review rules on its Agents screen.
