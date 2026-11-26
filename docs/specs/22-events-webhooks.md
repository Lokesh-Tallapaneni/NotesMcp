# F-22 — Events, SSE and provider webhooks

**Status:** Partial by provider.  
**Evidence:** `aggregator/events.py`, `services/webhooks.py`, `web/api/api/events.py` (actual route module: `web/api/events.py`), `web/api/webhooks.py`; tests `tests/web/test_sse_route.py`, `tests/web/test_webhook_route.py`, `tests/sources/test_github_webhook.py`.

## 1. Problem and context
Users and connected clients need timely notice when data changes. Polling every screen wastes requests and delays updates. Provider webhooks can reduce sync latency, while an internal event stream keeps browser tabs informed.

## 2. Goals and non-goals
**Goals:** Publish persisted change notifications; provide an authenticated SSE stream; verify provider webhook authenticity; prevent replay; keep polling/focus refresh as fallback.

**Non-goals:** Guarantee exactly-once event delivery to browsers, provide a durable general-purpose message bus, or claim all providers have webhook support.

## 3. Current behaviour
The dashboard uses `/api/v1/events` Server-Sent Events. Events notify that a change or sync occurred; clients refresh authoritative data. GitHub is the reference webhook implementation with HMAC-SHA256 verification and delivery-ID replay protection. Notion, Azure DevOps and Todoist webhook endpoints are documented as stubs/not wired in the reviewed README.

## 4. Requirements and acceptance criteria
- **EVT-01:** An authorized client can subscribe to the event stream.
- **EVT-02:** A committed item or sync change can generate a notification for active subscribers.
- **EVT-03:** Reconnection and page focus refresh recover state without relying on missed events.
- **EVT-04:** GitHub webhook requests are rejected when the secret is missing or the signature is invalid.
- **EVT-05:** A repeated GitHub delivery ID inside the replay window is processed at most once.
- **EVT-06:** Provider webhook support is labelled by actual implementation status.
- **EVT-07:** Event payloads contain minimal metadata; clients fetch protected details separately.

## 5. Edge cases and quality
Handle reverse-proxy buffering, dropped SSE connections, multiple browser tabs, replayed deliveries, event ordering, provider retry storms and worker restarts. SSE must not carry secrets or full sensitive item bodies unnecessarily.

## 6. Alternatives and trade-offs
Polling is robust but wasteful; SSE provides one-way push suitable for dashboards. WebSockets are unnecessary for server-to-browser notices. Webhooks improve provider freshness but add public ingress and secret management requirements.

## 7. Assumptions and open questions
- Define event retention and replay semantics for clients reconnecting with Last-Event-ID.
- Implement and test provider webhook support before advertising it.
- Multi-worker fanout needs shared infrastructure.
- Decide whether a durable internal event outbox is needed to guarantee notifications after crashes.

## 8. Revision history
- 2026-11-26 — Initial specification.
