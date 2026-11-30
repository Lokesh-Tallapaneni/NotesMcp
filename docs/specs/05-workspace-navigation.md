# F-05 — Workspace, navigation, Inbox and Review

**Status:** Implemented (web); Android compatibility remains in transition.  
**Evidence:** `services/today.py`, `services/nav.py`, `services/inbox.py`, `services/changes.py`, web page/template modules; `claudedocs/design/D01-review-and-inbox.md`; tests `tests/e2e/test_review_inbox.py`, `tests/web/test_nav_counts_match_lists.py`.

## 1. Problem and context
A task system must help a person decide what needs attention now, what is unsorted, and what changed because of an AI agent. Mixing these concepts makes counts misleading and creates duplicate work. The workspace separates daily execution, unsorted capture, review and activity history.

## 2. Goals and non-goals
**Goals:** Today shows due and planned work; Inbox shows unsorted tasks; Review shows agent changes awaiting a decision; Tasks and Notes provide broader lists; Activity records changes; navigation counts match their underlying lists.

**Non-goals:** Inbox is not a generic notifications feed. Source connection problems belong on Sources. Review is not the permanent audit log.

## 3. Current behaviour
The web UI has Today, Inbox, Review, Tasks, Notes, project/tag views, graph/map and item detail. Inbox is defined as open tasks without a project and due date, excluding archived and snoozed items. Review contains agent-originated changes awaiting Keep or Undo. Activity is a historical log. Today avoids duplicating due-today tasks in planned sections.

## 4. Requirements and acceptance criteria
- **NAV-01:** Every badge count is computed from the same filters as its destination list.
- **NAV-02:** Inbox excludes notes, completed, archived, snoozed, dated and project-assigned items.
- **NAV-03:** Review lists only pending agent changes and exposes per-change Keep and Undo.
- **NAV-04:** Bulk Keep/Undo affects exactly the selected change IDs and reports individual failures.
- **NAV-05:** Activity remains a historical view and is not cleared by reviewing a change.
- **NAV-06:** Today does not show an item twice when it is due today and also planned for today.
- **NAV-07:** Empty states explain the next useful action rather than showing a blank page.

## 5. Edge cases and quality
Counts must remain consistent after concurrent updates and review actions. Old /inbox bookmarks remain valid. Android clients may continue to use the legacy inbox response until their navigation is updated. Keyboard navigation and focus states must work for list actions.

## 6. Alternatives and trade-offs
A single mixed Inbox was simpler but conflated unsorted tasks, agent review and source errors. Separate destinations add navigation but give each queue a clear action and measurable count.

## 7. Assumptions and open questions
- Android tab naming and Review presentation need a dedicated compatibility release.
- Decide whether a user-configurable Inbox definition is desirable.
- Define whether review history needs filtering by task/session in addition to actor and time.

## 8. Revision history
- 2026-11-26 — Initial specification, incorporating D01.
