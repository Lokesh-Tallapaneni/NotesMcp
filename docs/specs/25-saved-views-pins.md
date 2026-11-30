# F-25 — Saved views, pins and navigation personalization

**Status:** Implemented.  
**Evidence:** `cache/_saved_views.py`, `cache/_pins.py`, `services/saved_views.py`, `services/pins.py`, `web/api/saved_views.py`, `web/api/pins.py`; tests `tests/web/test_saved_views.py`, `tests/web/test_pins.py`.

## 1. Problem and context
Users have different recurring ways of looking at their work. Fixed navigation alone cannot represent every personal workflow. Saved views and pins provide quick access without changing the underlying items.

## 2. Goals and non-goals
**Goals:** Save named queries/views, list and update them, pin important items, expose these shortcuts in navigation and palette.

**Non-goals:** Share views across users, build a full dashboard designer or create a second query language.

## 3. Current behaviour
Saved views persist view definitions in the local cache. Pins persist references to important items. Both have web API and UI support. Saved-view filtering uses the existing query/filter semantics.

## 4. Requirements and acceptance criteria
- **VIEW-01:** A saved view retains its name and supported query/filter definition after restart.
- **VIEW-02:** Updating or deleting a saved view affects only that view.
- **VIEW-03:** A saved view executes using the same filter semantics as global search.
- **VIEW-04:** Pinning/unpinning an item is idempotent.
- **VIEW-05:** Deleted or inaccessible items do not crash the pinned-items view.
- **VIEW-06:** Navigation and palette entries link to the correct view or item.

## 5. Edge cases and quality
Handle duplicate names, invalid saved filters, deleted targets and stale browser tabs. Keyboard and screen-reader labels must identify the destination.

## 6. Alternatives and trade-offs
Browser-only bookmarks are easy but do not synchronize across NotesMCP clients. Server-side persistence makes them available across web and MCP surfaces but currently remains tied to the local user dataset.

## 7. Assumptions and open questions
- Decide whether saved views should be exposed and managed through MCP.
- Decide whether view sharing or export is required.
- Define behaviour when a saved query uses a filter removed in a later version.

## 8. Revision history
- 2026-11-26 — Initial specification.
