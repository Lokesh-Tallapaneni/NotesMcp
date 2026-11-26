# F-12 — Notion connector

**Status:** Implemented; page-body and project-model limitations remain.  
**Evidence:** `sources/notion.py`, `adapters/notion/`, `tests/sources/test_notion_*.py`, `tests/adapters/notion/`.

## 1. Problem and context
Users keep notes and tasks in Notion databases. NotesMCP connects those records to the unified item model so they can be searched and related to tasks in other sources.

## 2. Goals and non-goals
**Goals:** Sync a configured database; map title, body, done, tags, project and due date; validate database schema; support supported writes and incremental sync.

**Non-goals:** Sync arbitrary Notion workspace pages, full block-based page bodies, or all Notion database property types.

## 3. Current behaviour
Each item is a page in a configured database. The connector maps the title property, Body rich-text, Done checkbox, Tags multi-select, Project select and Due date. Missing supported properties may be added on first connect. Initial sync paginates through database pages; incremental sync uses last_edited_time. Rich page block content is not synced as the item body. Project selection is flat. Dependencies and snooze are cache-only.

## 4. Requirements and acceptance criteria
- **NO-01:** The integration must be shared with the configured database; inaccessible databases produce a clear setup error.
- **NO-02:** The connector validates property types and fails clearly when configured relation/property names have incompatible types.
- **NO-03:** Initial sync is cursor-paginated and does not silently truncate the database.
- **NO-04:** Incremental sync fetches pages edited since the last successful checkpoint.
- **NO-05:** Supported writes update Notion before the cache.
- **NO-06:** Unsupported block content and property mappings are disclosed as limitations.
- **NO-07:** Provider credentials remain encrypted at rest.

## 5. Edge cases and quality
Handle pagination truncation, archived pages, deleted pages, schema changes, renamed select options, rich-text length limits, rate limits and revoked integration access.

## 6. Alternatives and trade-offs
Using a database property for Body is simpler and searchable but does not represent the full Notion page body. Full block traversal would provide fidelity at higher API and reconciliation cost.

## 7. Assumptions and open questions
- Decide whether full block-based page content should become a separate document entity.
- Decide whether hierarchical projects should map through Notion relations or remain flat.
- Define behaviour when a user renames configured properties after setup.

## 8. Revision history
- 2026-11-26 — Initial specification.
