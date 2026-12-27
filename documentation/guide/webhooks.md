# Outbound webhooks

An outbound webhook sends each change in NotesMCP to another program as a signed JSON `POST`, for example to n8n, Zapier or your own service. This page shows how to add a webhook, what each delivery contains, how to verify its signature, and how retries work.

To send a readable message to a person instead (Telegram, Slack and so on), use an [automation](automations.md). Webhooks *into* NotesMCP from GitHub are covered in [GitHub](../sources/github.md).

## Before you start

- Webhooks are under **Settings › Webhooks**. Managing them needs your own admin access: the web dashboard signed in as you, or a person key with `admin` scope. Agent keys are refused, since a webhook could copy your data out.
- The receiver must be reachable from the NotesMCP server. Addresses on the server itself or its local network are refused unless the server runs with `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1`.
- You can have up to 20 webhooks.

## Add a webhook

1. Open **Settings › Webhooks** and press **New webhook**.
2. Under **Address**, enter the receiver's URL, such as `https://hooks.example.com/notesmcp`.
3. Under **When**, tick the events you want.
4. Optional: under **Only if**, pick one **Project** (its sub-projects are included; **Every project** sends changes from everywhere), and press **Add a rule** to send only what meets your rules, such as "Stage changed to Won". They are the same rules automations use, in groups joined by "and" or "or": see [Conditions](automations.md#conditions).
5. Press **Add webhook**.
6. Copy the **Signing secret** shown now. It is shown only once; your receiver needs it to verify deliveries.
7. Press **Send test**. NotesMCP sends a `ping` event and shows the result, such as "Test delivered: HTTP 200 in 85 ms".

A new webhook sends what happens from now on, never earlier changes. Changes made in NotesMCP and changes a sync brought in are both sent.

## Events

| Event | In Settings | Sent when |
|---|---|---|
| `item.created` | Item created | An item was added here, imported, or brought in by a sync |
| `item.updated` | Item changed | Any other change to an item: title, text, due date, project, tags, plan… |
| `item.completed` | Task completed | A task was marked done, here or at its source |
| `item.reopened` | Task reopened | A done task was opened again |
| `item.archived` | Item archived | An item was archived |
| `item.restored` | Item restored | An archived item was restored |
| `item.deleted` | Item deleted | An item was deleted for good, here or at its source |
| `comment.created` | Comment added | A comment was added to an item |
| `record.created` | Record created | A [record](records.md) was added |
| `record.updated` | Record changed | A value of a record changed |
| `record.archived` | Record archived | A record was archived |
| `record.restored` | Record restored | An archived record was restored |
| `record.deleted` | Record deleted | A record was deleted for good |

A webhook added before record events existed sends only what it was set to; tick the record events to add them, and it sends those from then on. Refused changes and tag-only changes (renaming or deleting a tag) are not sent.

!!! note "Deleted items and project filters"
    An item deleted for good has no project left, so `item.deleted` reaches only webhooks set to **Every project**.

## What a delivery looks like

Each delivery is a `POST` with a JSON body and these headers:

| Header | Value |
|---|---|
| `Content-Type` | `application/json` |
| `User-Agent` | `NotesMCP-Webhooks` |
| `X-NotesMCP-Event` | The event, such as `item.completed` |
| `X-NotesMCP-Delivery` | A unique id for this delivery. A retry reuses it |
| `X-NotesMCP-Signature` | `sha256=` followed by the hex HMAC-SHA256 of the raw body, keyed with the signing secret |

The body:

```json
{
  "event": "item.completed",
  "delivery_id": "01JF8Q2V5Z3K9T6W1X4Y7N0M2B",
  "occurred_at": "2026-12-10T09:30:00+00:00",
  "actor": {"kind": "person", "label": "owner"},
  "project_id": "01JF8PZ6C0R4H2M8V1Q3S5T7W9",
  "item_id": "01JF8Q0A3D5F7G9H1J3K5L7M9N",
  "item": {
    "id": "01JF8Q0A3D5F7G9H1J3K5L7M9N",
    "title": "Pay rent",
    "body": "",
    "is_task": true,
    "done": true,
    "done_at": "2026-12-10T09:30:00+00:00",
    "due_at": "2026-12-10T00:00:00+00:00",
    "snoozed_until": null,
    "project_id": "01JF8PZ6C0R4H2M8V1Q3S5T7W9",
    "archived": false,
    "source": "local",
    "external_url": null,
    "created_at": "2026-12-01T08:00:00+00:00",
    "updated_at": "2026-12-10T09:30:00+00:00"
  },
  "changes": {"done": [false, true]}
}
```

| Field | Meaning |
|---|---|
| `event` | The event, as in the header |
| `delivery_id` | The same id as `X-NotesMCP-Delivery` |
| `occurred_at` | When the change happened |
| `actor.kind` | `person`, `agent`, `source` (a sync) or `system` (housekeeping, such as the archive clean-up) |
| `actor.label` | The key's label, or the source |
| `project_id`, `item_id` | The item and its project |
| `item` | The item when the event is queued, shortly after the change. `null` for `item.deleted` |
| `changes` | For edits: each changed field as `[before, after]`. Left out for `item.created` |

A record event has `record_id` and `record` instead of `item_id` and `item`:

```json
{
  "event": "record.updated",
  "delivery_id": "01JF8Q2V5Z3K9T6W1X4Y7N0M2C",
  "occurred_at": "2026-12-10T09:30:00+00:00",
  "actor": {"kind": "person", "label": "owner"},
  "project_id": "01JF8PZ6C0R4H2M8V1Q3S5T7W9",
  "record_id": "01JF8R1B4E6G8J0K2M4N6P8Q0S",
  "record": {
    "id": "01JF8R1B4E6G8J0K2M4N6P8Q0S",
    "type": "Deal",
    "type_id": "01JF8R0A3D5F7H9J1K3M5N7P9R",
    "title": "Acme renewal",
    "project_id": "01JF8PZ6C0R4H2M8V1Q3S5T7W9",
    "archived": false,
    "fields": {"name": "Acme renewal", "stage": "Won", "amount": {"amount": "1200.00", "currency": "EUR"}}
  },
  "changes": {"stage": ["New", "Won"]}
}
```

`fields` holds every field of the type as it is stored (`null` without a value). `changes` comes with `record.updated` only. For `record.deleted`, `record` holds the values it was deleted with and `archived` is `null`.

The `ping` event from **Send test** has only `event`, `delivery_id`, `occurred_at` and `webhook_id`. It is never retried.

## Verify the signature

Compute the HMAC-SHA256 of the **raw request body** (the bytes as received, before any JSON parsing) with the signing secret as the key, and compare it with the header in constant time. Reject the delivery if they differ.

=== "Python"

    ```python
    import hashlib
    import hmac
    import json
    import os
    from http.server import BaseHTTPRequestHandler, HTTPServer

    SECRET = os.environ["NOTESMCP_WEBHOOK_SECRET"].encode()  # the whsec_... value
    seen: set[str] = set()  # use a database in production


    def valid(body: bytes, header: str) -> bool:
        expected = "sha256=" + hmac.new(SECRET, body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, header)


    class Receiver(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            if not valid(body, self.headers.get("X-NotesMCP-Signature", "")):
                self.send_response(401)
                self.end_headers()
                return
            event = json.loads(body)
            delivery = event["delivery_id"]  # signed, unlike the header
            if delivery not in seen:  # a retry repeats the same id
                seen.add(delivery)
                print(event["event"], event.get("item_id"))  # a ping has no item_id
            self.send_response(204)
            self.end_headers()


    HTTPServer(("0.0.0.0", 8080), Receiver).serve_forever()
    ```

=== "Node.js"

    ```javascript
    const crypto = require("node:crypto");
    const http = require("node:http");

    const SECRET = process.env.NOTESMCP_WEBHOOK_SECRET; // the whsec_... value
    const seen = new Set(); // use a database in production

    function valid(body, header) {
      const expected = "sha256=" + crypto.createHmac("sha256", SECRET).update(body).digest("hex");
      const a = Buffer.from(expected);
      const b = Buffer.from(header || "");
      return a.length === b.length && crypto.timingSafeEqual(a, b);
    }

    http.createServer((req, res) => {
      const chunks = [];
      req.on("data", (c) => chunks.push(c));
      req.on("end", () => {
        const body = Buffer.concat(chunks);
        if (!valid(body, req.headers["x-notesmcp-signature"])) {
          res.writeHead(401).end();
          return;
        }
        const event = JSON.parse(body);
        const delivery = event.delivery_id; // signed, unlike the header
        if (!seen.has(delivery)) { // a retry repeats the same id
          seen.add(delivery);
          console.log(event.event, event.item_id); // a ping has no item_id
        }
        res.writeHead(204).end();
      });
    }).listen(8080);
    ```

Answer with any `2xx` status within 10 seconds. Do slow work after answering.

## Delivery, order and retries

- **When.** The `deliver_webhooks` job sends deliveries at once after a change and checks every minute.
- **Success.** Any `2xx` answer within 10 seconds (15 seconds for the whole answer). Redirects are not followed and count as a failure.
- **Retries.** A failed delivery is retried after 1, 5, 15 and 30 minutes, then given up.
- **Turned off after 10 failures.** Ten failed deliveries in a row turn the webhook off, and Settings shows the reason ("Off after 10 failed deliveries: …"). **Turn on** resumes from where it stopped, so it sends what happened in the meantime.
- **At least once.** A delivery can arrive more than once (for example after a restart mid-send). A retry keeps the same `X-NotesMCP-Delivery` id, so store the ids you have handled and skip repeats. Read the id from the body's `delivery_id` after checking the signature: the signature covers the body, not the header, so a replayed request could carry a changed header.
- **Order.** One webhook normally gets its new events in the order they happened, but a retried delivery can arrive after later ones, and an item event and a record event within the same moment can swap. Use `occurred_at` if order matters.

!!! note "Two servers on one Postgres database"
    During a Postgres handoff (`NOTESMCP_DATABASE_HANDOFF_WAIT_S`), the old and the new server can both send a delivery that was in flight. Deduplicating on the delivery id covers this too.

## Manage a webhook

Each webhook card shows its host, its events and project, and its state: "On · last delivered 3 minutes ago", "On · last 2 tries failed", or "Off". **Send test** is on the card; the **⋯** menu has:

- **Edit**: change the address, events, project or rules.
- **Turn off** / **Turn on**.
- **Call log**: the recent deliveries, with when, the event, the result (**Delivered**, **Will retry**, **Gave up**, with the HTTP status and number of tries), how long it took, and the start of the receiver's answer. Delivered entries are kept for a week; the last 100 failed ones are kept. Deleting a record for good erases its values from the entries about it, and removing a field of a record type with its values erases the entries about that type's records; their time, event and result stay. A delivery about a record deleted for good that still waits to be retried keeps its values until it succeeds or gives up. One that waits when you delete a field's values, or when you change its webhook to send less (fewer events, another project, new rules), is not sent; the log says why. Changing only the address keeps it: it goes to the new one.
- **New secret…**: makes a new signing secret, shown once. The old secret stops working at once, so the receiver rejects deliveries until you give it the new one.
- **Delete…**: stops all deliveries and deletes the call log and the secret. It cannot be undone.

A turned-off webhook keeps the change history it has not sent yet, so that turning it on can catch up. If it asked for record events, that includes the values of records deleted meanwhile. When that grows past 10,000 entries, the card says so; delete the webhook if you no longer need it.

## Operations

| Setting or signal | Effect |
|---|---|
| `NOTESMCP_WEBHOOKS_ALLOW_PRIVATE=1` | Allows receivers on the server itself or its local network |
| `[hooks] deliver_webhooks = false` in `config.toml` | Stops all webhook delivery |
| `notesmcp_webhook_failures{webhook}` on `/metrics` | Failed deliveries in a row for each webhook (10 turns it off) |

For more on running the server, see [Security](../deploy/security.md).
