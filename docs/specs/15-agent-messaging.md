# F-15 — Agent-to-agent messaging

**Status:** Implemented.  
**Evidence:** `agents/messaging.py`, `agents/wake_registry.py`, `web/api/agents.py`, `web/api/agents_ws.py`, migration `0008_agent_messaging.sql`; tests `tests/agents/test_messaging.py`, `tests/web/test_agent_thread.py`, `tests/web/test_agents_route_e2e.py`, `tests/web/test_agents_ws.py`.

## 1. Problem and context
Multiple AI clients may work on related tasks and need to exchange messages without using a shared human chat account. NotesMCP provides a provider-independent message broker so distinct MCP identities can communicate and the user can inspect the conversation.

## 2. Goals and non-goals
**Goals:** Identify agents by authenticated key identity; send, receive, acknowledge and list messages; support reply threading and broadcast; wake waiting receivers; expose a human-readable thread view.

**Non-goals:** Launch Claude/Codex processes, schedule work, guarantee agent execution, or provide a general-purpose public chat platform.

## 3. Current behaviour
Messaging is independent of model vendor. MCP tools include registration/identity, send, receive, acknowledgement, agent listing and message history operations. Messages persist; replies can reference earlier messages. Receive can wait for a bounded period. WebSocket notifications indicate incoming messages; clients retrieve message bodies through the inbox/drain flow. Thread history is exposed to authorized human-facing clients.

## 4. Requirements and acceptance criteria
- **MSG-01:** Two distinct authenticated agent identities can exchange a message.
- **MSG-02:** A receiver can wait for a message for a bounded duration and return promptly on timeout.
- **MSG-03:** A message remains persisted until acknowledged or retained according to the documented lifecycle.
- **MSG-04:** Replies retain a valid `reply_to` reference.
- **MSG-05:** WebSocket notification does not replace durable message retrieval.
- **MSG-06:** A caller can read only threads permitted by its identity and scope.
- **MSG-07:** Reconnecting clients can retrieve messages missed while disconnected.
- **MSG-08:** The thread view shows message order, sender, recipient and reply context.

## 5. Edge cases and quality
Handle duplicate sends, unknown recipients, revoked keys, disconnected sockets, wake-up races, unacknowledged inbox growth and messages from the same provider using separate identities. WebSocket events must not be treated as the source of truth.

## 6. Alternatives and trade-offs
Polling is easy but wasteful and slow; the implementation uses persisted messages plus wake notifications. WebSocket push is lightweight but requires a live connection, so clients must still fetch durable messages. Provider-specific identity would block cross-provider collaboration; key-based identity avoids that coupling.

## 7. Assumptions and open questions
- Define message retention and cleanup policy.
- Decide whether delivery receipts and read receipts are needed.
- Clarify maximum message size and inbox quotas.
- Multi-worker deployment needs a shared wake registry and event fanout; current single-process constraints apply.

## 8. Revision history
- 2026-11-26 — Initial specification. Explicitly distinguishes messaging from process execution.
