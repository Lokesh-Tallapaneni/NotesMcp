# F-01 — Items, tasks and notes

**Status:** Implemented  
**Owner:** Core domain  
**Evidence:** `src/notesmcp/core/models.py`, `core/services.py`, `services/items.py`, `services/item_updates.py`, `cache/unified.py`, `web/api/items.py`, MCP read/write tool modules; tests under `tests/core/`, `tests/web/test_item_page.py`, `tests/mcp_server/`.

## 1. Problem and context

NotesMCP needs one consistent representation for personal work and knowledge captured from several providers. Users and AI clients should create, read, update and organize information without learning each provider's data model. Tasks and notes share common identity and metadata but have different behaviours.

## 2. Goals and non-goals

**Goals**
- Provide stable NotesMCP item IDs (ULIDs) independent of provider IDs.
- Support task and note item types, title/body, tags, project, dates, state and source attribution.
- Expose the same domain behaviour through web, REST and MCP.
- Preserve upstream identity and provider-specific metadata for synchronized items.

**Non-goals**
- Replace the upstream provider's complete data model.
- Guarantee that every provider supports every field or write.
- Support arbitrary user-defined item types in the current contract.

## 3. Current scope

Items are stored through the domain service and storage port. Local SQLite is the active v1 server store. In multi-source mode, provider-backed records are normalized into the unified cache and retain source attribution. The API uses full 26-character ULIDs.

## 4. Requirements and acceptance criteria

- **ITEM-01:** A newly created item receives a unique 26-character ULID.
- **ITEM-02:** The system distinguishes task and note records in domain operations and views.
- **ITEM-03:** A task can be marked done and reopened; completion state is represented consistently across web, REST and MCP.
- **ITEM-04:** Updates validate fields and return the common error contract for invalid input.
- **ITEM-05:** Concurrent updates using an outdated `expected_updated_at` are rejected with a conflict rather than silently overwriting newer data.
- **ITEM-06:** Creation with a supported idempotency key returns the original created item when the same key is replayed within the configured TTL.
- **ITEM-07:** Item reads expose source attribution and change attribution where available.
- **ITEM-08:** Notes are not accidentally treated as actionable tasks in task-only views or task lifecycle operations.

## 5. Edge cases and quality requirements

- Empty or whitespace-only titles are rejected.
- Oversized bodies are rejected according to the configured domain limit.
- Deleted, archived, placeholder and provider-read-only records must not be presented as ordinary editable local tasks.
- A provider failure must produce a typed adapter error; it must not corrupt the local cache.
- Timestamps must retain offset-aware semantics; server-local day calculations use the configured server timezone.
- Keyboard and screen-reader users must be able to identify item type, state and available actions in the web UI.

## 6. Design and trade-offs

The domain core uses ports and adapters so storage and delivery layers do not own business rules. This costs some mapping code but prevents MCP and web behaviour from drifting. ULIDs provide stable sortable identifiers, while external IDs remain source-specific.

## 7. Assumptions and open questions

- The active server storage contract remains SQLite for v1.
- Short-ID prefix lookup is deferred; full ULIDs are required by MCP tools.
- Define whether custom item types are ever needed before extending the type model.
- Set and document a product-level maximum body size consistently across all entry points.

## 8. Revision history

- 2026-11-26 — Initial specification based on repository baseline review.
