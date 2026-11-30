# F-26 — Quick capture, command palette and bulk operations

**Status:** Implemented; individual action coverage varies by surface.  
**Evidence:** `services/palette.py`, `services/bulk.py`, `web/api/palette.py`, `web/api/bulk.py`, `web/static/`; tests `tests/web/test_palette_and_redirects.py`, `tests/web/test_palette_filters.py`, `tests/aggregator/test_bulk_operations.py`, `tests/e2e/test_quick_add.py`.

## 1. Problem and context
The value of a personal task system depends on how quickly information can be captured and acted on. Requiring users to navigate several forms or pages interrupts work. A command palette and bulk actions make common operations available in context.

## 2. Goals and non-goals
**Goals:** Capture a task or note quickly; parse supported tags, dates and project hints; search and navigate from a command palette; run validated bulk operations on a selected set.

**Non-goals:** Arbitrary shell command execution from the palette, unrestricted bulk mutation, or a natural-language agent planner in the current implementation.

## 3. Current behaviour
Quick-add and capture chips parse supported capture syntax. The palette supports search, filters, navigation and actions. Bulk operations are exposed through service/API paths and apply validated operations to selected items.

## 4. Requirements and acceptance criteria
- **CAP-01:** Quick capture creates an item with a valid title and returns its stable ID.
- **CAP-02:** Recognized capture tokens are removed from the title and applied to the intended field.
- **CAP-03:** Look-alike or invalid tokens remain ordinary text rather than being silently misinterpreted.
- **CAP-04:** Palette search uses the shared search parser and filter semantics.
- **CAP-05:** Palette actions require the same authorization and validation as their direct API equivalents.
- **CAP-06:** Bulk operations report successes and failures per item and never silently skip a failed mutation.
- **CAP-07:** A bulk request cannot exceed documented batch limits.
- **CAP-08:** Undo is offered only for operations with a safe inverse.

## 5. Edge cases and quality
Handle empty input, duplicate submissions, date parsing ambiguity, invalid tags, stale selected IDs, partial bulk failures and navigation while a request is pending. Palette and quick-add must be keyboard accessible and usable on narrow screens.

## 6. Alternatives and trade-offs
A full form provides more control but slows capture. Token-based quick add is fast but must be conservative about ambiguous text. Bulk operations save time but need per-item results and clear limits.

## 7. Assumptions and open questions
- Define exact supported capture grammar and maintain examples in tests.
- Decide whether bulk operations need a transactional all-or-nothing mode.
- Determine which operations can be safely undone after an upstream write.

## 8. Revision history
- 2026-11-26 — Initial specification.
