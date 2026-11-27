# F-04 — Search and remote discovery

**Status:** Implemented  
**Evidence:** `core/search_query.py`, `cache/_search.py`, `aggregator/remote_search.py`, `services/search.py`, `web/api/queries.py`; tests in `tests/core/test_query_to_filters.py`, `tests/cache/test_search_title_prefix.py`, `tests/production/test_repro_search.py`, `tests/production/test_repro_remote_search.py`.

## 1. Problem and context

Users otherwise have to search every provider independently. NotesMCP provides one query language across local cached information and selected live provider searches, with freshness and source information so users can judge whether results are current.

## 2. Goals and non-goals

**Goals**
- Provide a consistent search syntax through MCP, REST and the web search/palette.
- Search item title, body, identifiers, tags, project and supported provider metadata.
- Support filters for source, project, tags, state, type, assignee and due date.
- Search configured providers live when local results are insufficient or the selected mode requests it.
- Make freshness and unsynchronized remote hits visible.

**Non-goals**
- Search arbitrary files or full page-block content from every provider.
- Guarantee global ranking equivalence across providers.
- Treat a remote search hit as a synchronized NotesMCP item before import.

## 3. Current behaviour

Local full-text search uses SQLite FTS5. Query syntax includes plain terms and structured filters such as `source:`, `project:`, `#tag`, `is:`, `assignee:`, `type:`, `state:` and `due:`. Invalid values for known filter prefixes are reported. Remote mode supports GitHub, Azure DevOps, Todoist and Notion under a bounded time budget and source rate-limit checks. Remote results are marked unsynced; `import_remote` creates a normal item.

## 4. Requirements and acceptance criteria

- **SRCH-01:** The same query has equivalent filter semantics through MCP and web.
- **SRCH-02:** A query containing only filters returns matching items newest first.
- **SRCH-03:** Unknown ordinary words remain search terms; invalid values for known filters return a validation message.
- **SRCH-04:** Search results include a useful highlighted snippet and identify which sources were searched and their freshness.
- **SRCH-05:** Remote hits are marked `synced: false` until imported.
- **SRCH-06:** Remote search respects configured timeout and rate-limit floors; a failing source does not fail the whole search.
- **SRCH-07:** Cursor pagination returns each item once while concurrent writes occur.

## 5. Edge cases and non-functional needs

- Empty queries and filter-only queries must have defined behaviour.
- Provider timeouts, rate limits and partial outages must be represented per source.
- Search must not leak records from a source the caller cannot access.
- Snippets must escape untrusted provider text before HTML rendering.
- Search performance targets for large datasets remain **TBD**; benchmark against realistic cache sizes before publishing numeric SLAs.

## 6. Alternatives and trade-offs

Live-searching every provider on every keystroke gives freshness but is slow and rate-limit-heavy. The selected approach uses local-first FTS5 and bounded remote discovery. A future external search engine may be warranted for larger installations, but is not needed for the current single-user product.

## 7. Assumptions and open questions

- Define a measurable target for local search latency and index size.
- Decide whether completed Todoist tasks and provider comments should be searchable.
- Determine how source freshness should be weighted in ranking.

## 8. Revision history

- 2026-11-26 — Initial specification.
