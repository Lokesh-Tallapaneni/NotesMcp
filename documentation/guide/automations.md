# Automations

An automation sends a message you write when something happens in NotesMCP, for example "when a task in Work is completed, send me its title and link on Telegram". This page shows how to set up a channel, write an automation and its message, try it on past events, turn it on, and what happens when delivery fails.

!!! info "Automations or webhooks?"
    An automation sends a **sentence to a person** through a chat or notification service. An [outbound webhook](webhooks.md) sends this server's **raw change events** to another program. Use whichever fits; they work independently.

```mermaid
flowchart LR
    C[A change in NotesMCP] --> W{When: does the event match?}
    W -- no --> X[Nothing sent]
    W -- yes --> O{Only if: do the conditions hold?}
    O -- no --> X
    O -- yes --> M[Render the message]
    M --> R{Over the per-minute limit?}
    R -- no --> S[Send through the channel]
    R -- yes --> F["Fold into one …and N more message"]
    F --> S
```

## Before you start

- Automations are under **Settings › Automations**.
- Channels, turning automations on and off, and changing an automation that is on need your own admin access: the web dashboard signed in as you, or a person key with `admin` scope. An agent key may only write drafts (see [What agents may do](#what-agents-may-do)).
- A channel that sends to an address on this computer or its network (a self-hosted receiver) needs the server started with `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1`. Without it, such addresses are refused.

## Step 1: add a channel

A channel is where messages go. It holds the request NotesMCP sends (address, headers, body) and any secrets it needs.

1. In **Settings › Automations**, press **Add a channel** (shown while you have none) or, once you have one, **Add channel** under **Channels**.
2. Pick the **Kind**. Each kind fills in a ready request:

    | Kind | Secrets it asks for | Where to get them |
    |---|---|---|
    | Telegram | `bot_token`, `chat_id` | Make a bot with @BotFather for the token; message it, then read your chat id |
    | Slack | `webhook_url` | An incoming webhook URL from your Slack app |
    | Discord | `webhook_url` | Channel settings › Integrations › Webhooks › Copy URL |
    | Microsoft Teams | `webhook_url` | An incoming webhook (or Workflows) URL for the channel |
    | ntfy | `topic` | Pick a hard-to-guess topic; change the address for your own ntfy server |
    | Generic JSON | none | Your own receiver: the event as JSON, optionally signed like webhooks |

3. Give it a **Name** (up to 80 characters).
4. Type each secret in its box. Secrets are stored encrypted with the master key and are never shown again, in Settings, previews or the run history.
5. Optional: open **Request (address, headers, body)** to change the request. Write `{{ secrets.name }}` anywhere in it for a value kept encrypted; a box for that secret appears. For **Generic JSON**, you can tick **Sign each send (HMAC-SHA256), as webhooks do**.
6. Press **Add channel**.
7. Press **Send test** on the channel. It sends a sample message now and shows how the receiver answered.

When you turn signing on, NotesMCP shows the channel's signing secret once; copy it then. Each send then carries `X-NotesMCP-Signature: sha256=<hex>`, checked the same way as a [webhook signature](webhooks.md#verify-the-signature).

### Request rules

| Rule | Detail |
|---|---|
| Methods | `POST`, `PUT`, `PATCH` or `GET` |
| Body types | `application/json`, `text/plain` or `application/x-www-form-urlencoded`. A JSON body must still be valid JSON after the message is filled in |
| Headers | Up to 10. NotesMCP sets `Host`, `Content-Length`, `User-Agent`, `X-NotesMCP-Signature`, `X-NotesMCP-Delivery` and the connection headers itself, so a channel cannot |
| Address | May use secrets and fixed text only, never an item's fields, so nobody who can edit an item can choose where your secrets go |
| HTTPS | A channel that carries secrets or a signature must use `https://`; for such a channel, plain `http://` is allowed only to an address on this computer or its network, and only with `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1`. A channel with neither may use a public `http://` address, but its messages then travel unencrypted, so prefer `https://` |
| Count | Up to 20 channels |

Deleting a channel also deletes its secrets and every automation that sends through it; the dialog says how many.

## Step 2: write an automation

1. At the top of **Settings › Automations**, press **New automation**. It appears once you have a channel. You can have up to 50 automations.
2. **Name** it (up to 80 characters).
3. Under **When**, tick one or more events:

    | Event | Happens when |
    |---|---|
    | Item created | A task or note was added, here or at a source |
    | Item changed | A field changed: title, text, due date, project… |
    | Task completed | A task was marked done |
    | Task reopened | A done task was opened again |
    | Item assigned | Someone was assigned, or it became yours |
    | Item archived | An item was archived |
    | Item restored | An archived item was brought back |
    | Item deleted | An item was deleted for good, here or at its source |
    | Comment added | Someone commented on an item |
    | Record created | A [record](records.md) was added |
    | Record changed | A value of a record changed. A save that changes nothing is no event |
    | Record archived | A record was archived |
    | Record restored | An archived record was brought back |
    | Record deleted | A record was deleted for good |

    An edit of a record **type** (a renamed field, a new default) is not a change to its records.

4. Under **Only if**, press **Add a rule** to narrow it down (optional; see [Conditions](#conditions)).
5. Under **Then send**, pick the channel under **Through** and write the **Message** (see [Write the message](#write-the-message)). **Fields you can use** lists every field the chosen events offer.
6. Set **At most per minute** (1 to 120, default 20). More than that in one minute is folded into one message.
7. Press **Preview** and **Last 7 days** to try it (see [Step 3](#step-3-try-it-on-real-events)).
8. Press **Save, off**. A new automation is always saved off.

## Conditions

**Only if** holds groups of rules. A rule is a field, a check and a value: *Stage* · *changed to* · *Won*. The rules of a group join as **All of these** or **Any of these**, and the groups join with **and** or **or**, so "(stage changed to Won and amount is more than 900) or (priority is high)" is two groups joined by **or**. [Webhooks](webhooks.md) use the same rules.

| About | Fields |
|---|---|
| The change | Event, who changed it (you, an agent, a sync, NotesMCP itself), changed fields |
| An item | Title, project, tags, task or note, source, assignee, priority, done, due |
| A record | Record type, project, title, archived |
| A record type's own fields | Every field you defined. With several types, pick one under **Offer the fields of** |

Each field offers the checks that fit its kind:

| Kind | Checks |
|---|---|
| Text, email, web address | is, is not, is any of, is none of, contains, does not contain (capitals do not matter) |
| One of a list, link to a record | is, is not, is any of, is none of |
| Project | The same; its sub-projects count too |
| Number, percent, money | is, is not, is more than, is at least, is less than, is at most. Money compares only within one currency |
| Date, date and time | is, is not, is before, is after. A day is a day in the server's time zone |
| Yes or no | is |
| Tags and lists | has any of, has all of, has none of |
| Assignee | is me, is, is not, is any of, is none of |
| Any field that can be empty | is empty, is not empty |
| Any field whose old value is logged | changed, changed to, changed from (only for **Item changed**, **Record changed** and the task events) |

!!! warning "What is not there never matches"
    - A rule about a record does not hold for an item's event, nor the other way round.
    - A rule about a field the record's type does not have (any more) does not hold, **is not** and **is empty** included. Renaming a field does not change the rules and messages that name it: choose the new name in them too.
    - A field with no value meets only **is empty**. "Stage is not Won" does not hold for a deal without a stage; add "or stage is empty" to include those. An item without tags does meet "has none of".

A rule an event could never meet is refused when you save, naming the rule: for example an item rule with **Record created**, or any item rule with **Item deleted**, since an item deleted for good keeps only its id. To react to items and records in one automation, put their rules in separate groups joined by **or**.

An automation takes up to 10 groups of 20 rules, and 50 values in one rule. Under **And an expression (advanced)**, a Jinja expression over the message fields, such as `item.title | length > 10` (up to 500 characters), must also be true.

Automations saved before joined conditions keep their meaning; they open as the rules they stand for.

### In the API

`write_automation` and the webhook routes take the same `conditions`:

```json
{
  "match": "any",
  "groups": [
    {"match": "all", "rules": [
      {"field": "record.fields.stage", "record_type": "01JF8R…", "op": "changed_to", "value": "Won"},
      {"field": "record.fields.amount", "record_type": "01JF8R…", "op": "gt", "value": {"amount": "900", "currency": "EUR"}}
    ]},
    {"match": "all", "rules": [
      {"field": "item.project", "op": "is", "value": "01JF8P…"},
      {"field": "item.priority", "op": "any_of", "value": ["high", "medium"]}
    ]}
  ]
}
```

`GET /api/v1/automations/catalog` lists every field with its operators, and each record type's id and fields. A wrong rule is answered by its path, such as `conditions.groups[0].rules[1].value`, with what was expected. A percent is written as stored: `0.25` is 25%.

## Write the message

The message is a [Jinja](https://jinja.palletsprojects.com/) template. The default is:

```jinja
✅ {{ who.name }} completed {{ item.title }}{% if item.project %} in {{ item.project }}{% endif %}
{{ item.url }}
```

### Fields

| Field | Holds | Example |
|---|---|---|
| `event.name` | The event's name | `item.completed` |
| `event.label` | The event in words | `Task completed` |
| `event.at` | When it happened (ISO time) | `2026-12-25T10:02:11+00:00` |
| `event.at_text` | When it happened, in words, in the server's zone | `Fri 25 Dec 15:32` |
| `who.name` | Who made the change: "You", an agent or a source | `You` |
| `who.kind` | `person`, `agent`, `source` (a sync) or `system` | `agent` |
| `server.url` | This server's address | `https://notes.example.com` |
| `item.title` | The title, links shown as their text | `Pay rent` |
| `item.ref` | How people quote it: `#123`, or the source's own number | `#42` |
| `item.url` | A link to the item on this server | |
| `item.kind` | `task` or `note` | `task` |
| `item.done` | Whether the task is done | `true` |
| `item.project` | The project's path, or empty | `Home › Bills` |
| `item.tags` | The tags, a list | `["money", "monthly"]` |
| `item.due` | When it is due (ISO time), or empty | |
| `item.due_text` | When it is due, in words, in the server's zone | `Thu 31 Dec 09:00` |
| `item.assignee` | Who it is assigned to, or empty | `Sam` |
| `item.priority` | Its priority, or empty | `high` |
| `item.body` | The text (Markdown) | |
| `item.source` | The source it lives in | `local` |
| `item.source_url` | The item's page at its source, or empty | |
| `record.title` | The record's title, as its table shows it | `Acme renewal` |
| `record.url` | A link to the record; empty once it is deleted | |
| `record.type` | The name of its record type | `Deal` |
| `record.project` | The project's path | `Work › Sales` |
| `record.archived` | Whether it is archived | `false` |
| `record.fields.<name>` | One of its own fields. Money reads `1200.00 EUR`, a link to a record reads as that record's title, and a field without a value is empty | `Won` |
| `change.fields` | **Item changed** and **Record changed** only: the fields this change set | `["due_at", "title"]` |
| `change.before` / `change.after` | **Item changed** and **Record changed** only: each changed field's value before and after | `{"title": "Rent"}` |
| `comment.body` | **Comment added** only: the comment's text. Empty for a comment on a synced item, which its source keeps | |

### Filters

Besides Jinja's own filters, these are available:

| Filter | Does |
|---|---|
| `date(fmt)` | A time in the server's zone, with a `strftime` format (default like `Fri 25 Dec 15:32`) |
| `ago` | A time as "3 hours ago" or "in 2 days" |
| `markdown_to_text` | Markdown as plain text (links as their text) |
| `escape_html` | Text safe inside HTML (a chat's HTML parse mode) |
| `escape_markdown` | Text safe inside Telegram's MarkdownV2 |
| `tojson` | A value as JSON: the way to put text in a JSON body |
| `urlencode` | A value made safe inside a URL |
| `truncate(n)` | Cut to n characters |

Examples:

```jinja
📌 {{ item.title }} is due {{ item.due | date("%a %d %b") }}
```

```jinja
{{ who.name }} changed {{ change.fields | join(", ") }} on {{ item.ref }}: {{ item.url }}
```

```jinja
💬 {{ comment.body | markdown_to_text | truncate(200) }} ({{ item.title }})
```

```jinja
🎉 {{ record.title }}: {{ change.before.stage }} → {{ change.after.stage }}, {{ record.fields.amount }}
```

The `item` fields are empty for a record's event and the `record` fields for an item's, so one message can serve both: `{{ item.title or record.title }}`. Saving tries the message once for each kind of event you ticked.

Templates run in a sandbox with limits, so a template cannot hold up the server:

| Limit | Value |
|---|---|
| Template length | 8,000 characters |
| Rendered message | 64,000 characters |
| Time to render one message | 2 seconds |
| Condition expression | 500 characters |

## Step 3: try it on real events

Neither of these sends anything:

- **Preview** renders the message for your newest matching event of the last week, or for a sample event when none matched ("No matching event this week; a sample:").
- **Last 7 days** shows how many messages the automation would have sent over the last 7 days, per day, with the newest of them. An agent can backtest up to 30 days, and 5,000 changes to items and as many to records.

Both show items and records as they are now, not as they were when the event happened, and a deleted record as "(a deleted record)" without its values, though the message really sent for it has them. Its values are erased once every automation and webhook that asked for them has read them. Your admin access also sees the channel's full request, with secrets shown as `{{ secrets.name }}`.

## Step 4: turn it on

Press **Turn on** on the automation. From then on it sends what happens; it never sends the backlog from before.

If an agent changed a draft after you opened it, turning it on is refused (`409`), so what goes live is always what you read. Reload and check it again.

**Turn off** stops it. **History** shows its last 50 runs and their results (**Delivered**, **Will retry**, **Gave up**).

## Delivery and failures

Delivery runs on the `deliver_automations` job, at once after a change and every minute.

- **Retries.** A failed send (no `2xx` answer) is retried after 1, 5, 15 and 30 minutes. While one message waits for a retry, that automation's later messages wait behind it, so they arrive in order.
- **Channel off after 10 failures.** Ten failed sends in a row turn the channel off, with the reason shown on it. Events the job reads while a channel is off are skipped, not queued, so they are never sent; an event from while it was off that the job reads only after the channel is back on is still sent. Messages already waiting to be sent or retried when it turned off stay waiting, and turning the channel back on sends them at once.
- **Editing a channel.** Changing a channel's address, headers, body, signing or one of its secrets means messages queued for it before the edit are not sent to the new destination: when delivery next takes each one (once the channel is on), it is recorded in the history as failed, with the reason "the channel's address or request changed after this was queued". A send already under way when you save the edit still finishes to the old destination. Renaming a channel, or saving a secret with its current value, keeps queued messages.
- **Problems with the automation itself** never count against the channel, which other automations share. A message that cannot be rendered for an event is recorded in the automation's history and not retried. A condition that cannot be evaluated turns the automation off, with the reason.
- **Bursts.** More events than **At most per minute** in one minute become one message, "…and N more (…) in the last minute, not sent one by one.", at most one a minute. In that message `event.name` is `folded`.
- **Order.** Messages normally go out in the order things happened; an item event and a record event within the same moment can swap, and `event.at` says when each happened.
- **Records.** Every change to a record is read once, even when the record changed hundreds of times in a minute or was deleted before delivery ran.
- **Repeats.** Delivery is at least once. Each send carries `X-NotesMCP-Delivery`; a receiver can drop a repeated id.
- **Pause all delivery.** `[hooks] deliver_automations = false` in `config.toml` stops the job.

## What agents may do

Any AI connected over MCP can draft automations with four tools: `automation_catalog` (the events, fields, the rules and each record type's fields, your channels by name, presets and filters), `find_automations`, `try_automation` (preview or backtest) and `write_automation`.

**Describe it** on the Automations page does this for you: say what you want, pick one of your agents, and it drafts the automation in its chat with those tools.

What an agent saves is always a draft:

- It cannot turn an automation on, change one that is on, or delete one that is on or has ever been on.
- It cannot see or change channels or secrets; it picks a channel by name.
- Its previews show the message, not the channel's request.

A draft by an agent reads "Draft by *name* · turn it on to start". Check it with **Preview** and **Last 7 days**, then turn it on yourself.
