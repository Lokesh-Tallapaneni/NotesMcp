# F-19 — Web application and live updates

**Status:** Implemented.  
**Evidence:** `web/app.py`, `web/router.py`, `web/pages/`, `web/templates/`, `web/static/`, `web/api/events.py`; tests `tests/e2e/`, `tests/web/`.

## 1. Problem and context
Users need a human interface to the same information exposed to AI clients. The web app provides capture, review, search, planning, navigation and settings without creating a second business-logic implementation.

## 2. Goals and non-goals
**Goals:** Responsive dashboard; share domain services with MCP; support keyboard navigation; provide accessible pages and forms; show live changes; work on a local-first single-host deployment.

**Non-goals:** Multi-tenant SaaS, multi-worker horizontal scaling, or a rich collaborative editor in the current architecture.

## 3. Current behaviour
FastAPI serves server-rendered pages and REST APIs. Templates and vendored htmx support interactive updates. Pages include Today, Inbox, Review, Tasks, Notes, projects, tags, graph/map, item detail and Settings. SSE at `/api/v1/events` notifies clients about changes; clients refresh relevant content and use focus/timer fallback. The UI uses keyboard shortcuts and supports reduced motion. Deployment defaults to one worker because registries, locks and rate-limit state are process-local.

## 4. Requirements and acceptance criteria
- **WEB-01:** Web and MCP operations call the same domain service layer.
- **WEB-02:** Core workflows work at desktop and mobile viewport sizes.
- **WEB-03:** Keyboard users can navigate lists and trigger documented shortcuts.
- **WEB-04:** Interactive controls expose labels, focus states and accessible names.
- **WEB-05:** SSE reconnects or falls back to page refresh without losing persisted data.
- **WEB-06:** A change from another actor can be surfaced as a new-changes notice.
- **WEB-07:** Reduced-motion preference disables non-essential motion.
- **WEB-08:** A one-worker deployment is enforced/documented until shared coordination is implemented.

## 5. Edge cases and quality
Handle stale tabs, SSE disconnects, duplicate notifications, browser storage unavailable, reverse-proxy buffering, session expiry and narrow viewports. Never rely on an SSE event as the only record of a mutation.

## 6. Alternatives and trade-offs
A SPA would offer richer client state but add build/runtime complexity. Server-rendered pages with small progressive enhancements fit the personal single-host product and work with limited client JavaScript. SSE is simpler than bidirectional WebSockets for server-to-browser change notifications.

## 7. Assumptions and open questions
- Define browser support policy and accessibility conformance target.
- Consider a richer editor only when inline editing/AI assistance requirements are settled.
- Horizontal scaling requires shared rate limits, event fanout and wake registry.

## 8. Revision history
- 2026-11-26 — Initial specification.
