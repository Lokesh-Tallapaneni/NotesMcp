# F-10 — Todoist connector

**Status:** Implemented; provider parity gaps documented.  
**Evidence:** `sources/todoist.py`, `adapters/todoist/`, `tests/sources/test_todoist_*.py`, `tests/adapters/todoist/`.

## 1. Problem and context
Todoist users need to see and manage their tasks alongside notes, issues and work from other services. NotesMCP maps Todoist tasks into its common item model while preserving Todoist as the upstream task store.

## 2. Goals and non-goals
**Goals:** Sync projects, labels, sections and tasks; map task content, description and completion; support supported writes; use incremental sync tokens.

**Non-goals:** Sync task comments in the current connector, mirror every Todoist feature, or claim local-only metadata is stored in Todoist.

## 3. Current behaviour
Todoist tasks map to items, projects to projects and labels to tags. Project hierarchy is supported. Priorities and sections appear as synthetic tags; subtasks are represented as local dependencies. Local cache supports FTS5. User-added dependencies, snooze and archive are cache-only. Comments are not synced. Priority/section synthetic tags are derived during sync and do not write back as native changes.

## 4. Requirements and acceptance criteria
- **TD-01:** Initial sync imports projects, labels, sections and tasks.
- **TD-02:** Subsequent sync uses Todoist sync tokens and persists the new token only after processing the returned changes.
- **TD-03:** Supported writes call Todoist before updating the cache.
- **TD-04:** Task completion maps consistently to NotesMCP done state.
- **TD-05:** Synthetic priority and section tags are distinguishable from user-created tags.
- **TD-06:** Upstream task deletion is reflected in the local cache without deleting unrelated local items.
- **TD-07:** API limits and credential errors are reported as source health, not hidden as empty results.

## 5. Edge cases and quality
Handle recurring task advancement, deleted projects, sections renamed upstream, rate limits, sync-token invalidation and partial failures. Cache-only metadata must be called out before a cache rebuild.

## 6. Alternatives and trade-offs
Mapping priority/section into synthetic tags makes them visible in the common model but loses native edit semantics. Native fields would be more precise but require extending the domain model and UI.

## 7. Assumptions and open questions
- Decide whether comments and native priority/section write-through are required.
- Define a safe mapping for Todoist recurrence before supporting recurrence writes.
- Document exact behaviour for archived projects and completed recurring tasks.

## 8. Revision history
- 2026-11-26 — Initial specification.
