# F-08 — Multi-source aggregation and unified information model

**Status:** Implemented.  
**Evidence:** `aggregator/`, `sources/`, `core/ports.py`, `cache/unified.py`, migrations `0002_split_to_unified.sql`, `0005_item_links.sql`, `0010_item_relationships.sql`, `0012_sync_checkpoints.sql`; tests `tests/aggregator/`, `tests/cache/test_unified_cache.py`.

## 1. Problem and context
Users keep tasks and knowledge in separate services. AI clients otherwise need separate integrations and provider-specific schemas. NotesMCP normalizes common concepts into one model while retaining the source as the system of record where applicable.

## 2. Goals and non-goals
**Goals:** Query multiple sources through one domain interface; preserve provider identity; support local discovery and relationship views; isolate provider failures; allow source-specific configuration and sync.

**Non-goals:** Full bidirectional parity for every provider field, replacing upstream systems of record, or guaranteeing conflict-free concurrent edits across providers.

## 3. Current behaviour
The aggregator registers configured sources, delegates reads and writes, maintains a unified local cache and runs bounded synchronization. Provider-owned edges are refreshed by sync; manual edges are retained. The architecture is ports-and-adapters: core domain does not depend on source adapters or delivery layers.

## 4. Requirements and acceptance criteria
- **AGG-01:** Each imported entity retains source identity and external identifier.
- **AGG-02:** A source outage is isolated and reported without making healthy sources unusable.
- **AGG-03:** Sync checkpoints allow bounded runs to resume after item/time limits.
- **AGG-04:** A sync operation reports source, status, counts, duration and freshness/error details.
- **AGG-05:** A write to a provider-backed record is sent to the owning provider before its cache representation is updated.
- **AGG-06:** Provider-owned relationships can be replaced on sync without deleting manually created relationships.
- **AGG-07:** Unsupported operations return a clear source-specific error.
- **AGG-08:** Remote search results remain marked unsynced until explicitly imported.

## 5. Edge cases and quality
Handle provider rate limits, pagination, partial runs, stale credentials, upstream deletion, conflicting edits, duplicate imports and placeholder relationships. Preserve raw provider fields needed for future remapping. Never claim a field is synchronized when it is cache-only.

## 6. Alternatives and trade-offs
Pure live federation avoids cache staleness but makes every search dependent on provider latency and availability. Full replication increases complexity and risks divergence. The chosen hybrid cache supports fast search while providers remain authoritative for provider-owned fields. Blob sources use whole-document last-writer-wins and suit personal-scale datasets.

## 7. Assumptions and open questions
- Current server runtime is single-process and SQLite-backed; scaling beyond this needs shared coordination primitives.
- Define conflict resolution for simultaneous edits upstream and in NotesMCP.
- Determine when a connector should support write-through versus read-only sync.
- Preserve provenance for AI-generated relationships if introduced.

## 8. Revision history
- 2026-11-26 — Initial specification.
