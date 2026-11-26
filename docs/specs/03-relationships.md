# F-03 — Relationships, hierarchy and dependencies

**Status:** Implemented  
**Evidence:** `core/relationships.py`, `core/wikilinks.py`, `cache/_relationships.py`, `aggregator/service.py`, `services/graph.py`, `web/api/links.py`, `web/api/dependencies.py`; tests in `tests/core/test_relationships.py`, `tests/aggregator/test_relationships_service.py`, `tests/web/test_relationships_routes.py`, `tests/web/test_links_and_blockers.py`.

## 1. Problem and context

Information is useful when its connections are visible. A task may belong to a project, block another task, duplicate another item, or be mentioned by a note. When information comes from several providers, relationships must be represented in NotesMCP rather than requiring users to understand each provider's link format.

## 2. Goals and non-goals

**Goals**
- Represent parent/child hierarchy, directed dependencies and cross-links.
- Explain why a task is blocked and show related items.
- Preserve source-created relationships while allowing user-created relationships.
- Detect cycles before accepting parent or dependency changes.
- Resolve note wikilinks and display incoming references.

**Non-goals**
- Infer and silently persist AI-generated relationships.
- Guarantee every upstream relationship type can be written back.
- Build a general-purpose graph database or arbitrary graph query language.

## 3. Current behaviour

Items have at most one parent. Dependencies are directed from blocker to blocked item. Cross-links are stored separately as item links with types such as related, implements, references and duplicates. Source-created edges are refreshed during source sync; manually created edges are retained. References to unsynced upstream items can be represented as placeholders. `[[Note title]]` syntax resolves note references.

## 4. Requirements and acceptance criteria

- **REL-01:** A parent can have at most one parent per item; attempts to create a cycle are rejected.
- **REL-02:** A dependency is directional and the UI/MCP representation identifies blocker and blocked item unambiguously.
- **REL-03:** Adding a dependency that creates a cycle returns `cycle_detected`.
- **REL-04:** Completing a task with unresolved blockers returns `blocked_by_dependencies` and identifies blocker IDs.
- **REL-05:** Source sync replaces source-owned edges but never deletes user-created edges.
- **REL-06:** An upstream relation outside the current sync scope is retained as a placeholder with its upstream reference.
- **REL-07:** Wikilinks resolve case-insensitively; unknown targets offer creation and ambiguous titles lead to search rather than arbitrary selection.
- **REL-08:** Relationship views and the MCP relationship tool show enough context to explain a blocker chain.

## 5. Edge cases and quality

- Deleting or archiving a linked item must not leave dangling references.
- Re-syncing the same provider relationship must not create duplicate edges.
- Cross-source relationships must use NotesMCP item IDs, not assume provider IDs share a namespace.
- Graph pages need keyboard-accessible alternatives to drag or pointer-only navigation.

## 6. Design and trade-offs

A relational representation is sufficient for the current graph use cases and keeps SQLite as the primary store. A dedicated graph database would add deployment and consistency complexity without a demonstrated query requirement. Source ownership is recorded so sync can safely distinguish imported and manual edges.

## 7. Assumptions and open questions

- The current relationship vocabulary is intentionally limited. New types should be added with clear directionality and UI wording.
- AI-inferred edges, if introduced, need confidence, provenance and an explicit confirmation workflow.
- Determine whether all provider-specific relationship types should be retained as raw metadata even when no normalized equivalent exists.

## 8. Revision history

- 2026-11-26 — Initial specification; future AI inference explicitly excluded.
