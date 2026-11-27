# F-06 — Dates, planning, recurrence, snooze and reminders

**Status:** Partial by surface and provider.  
**Evidence:** `core/dates.py`, `core/recurrence.py`, `services/plans.py`, `services/recurrence.py`, `services/today.py`; design notes A03, E01–E04; tests `tests/core/test_recurrence.py`, `tests/services/test_plans.py`, `tests/web/test_reminders.py`.

## 1. Problem and context
People need to distinguish a deadline from an intention to work on something. They also need recurring work, temporary deferral and reminders. Treating all dates as due dates creates false urgency; reminders also behave differently across browsers and phones.

## 2. Goals and non-goals
**Goals:** Parse natural-language dates; retain timezone-aware instants; support due dates, snooze, planned-for dates, recurrence and reminders; make overdue, waiting and done states consistent.

**Non-goals:** A full calendar replacement, cross-provider recurrence parity, guaranteed browser push when the app is closed, or a provider-independent notification delivery guarantee.

## 3. Current behaviour
Server timezone is configurable. Due date and snooze timestamps retain offsets; stored audit timestamps are UTC. Planning is separate from due dates and uses a local plan table. Recurrence rules support daily, weekdays, weekly, biweekly, monthly, yearly and intervals. Completing a recurring local task spawns its next occurrence; reopening withdraws an untouched follow-up. Web reminders rely on browser notifications while a tab is open; Android has local reminder behaviour. Provider parity is limited: Todoist-native recurrence is not written through by NotesMCP.

## 4. Requirements and acceptance criteria
- **TIME-01:** A date-only due value is not treated as a timed reminder.
- **TIME-02:** A planned date never changes the task's deadline or overdue status.
- **TIME-03:** A task planned for today appears once in the correct Today section.
- **TIME-04:** Recurrence calculation handles month-end and leap-year dates without generating a backlog of past occurrences.
- **TIME-05:** Completing the same recurring item twice creates at most one follow-up.
- **TIME-06:** Reopening a recurring item withdraws only an untouched, open follow-up.
- **TIME-07:** Invalid recurrence phrases return a validation error with examples.
- **TIME-08:** Web reminders request browser permission only after a user gesture and announce each task once per due instant while an eligible tab is open.
- **TIME-09:** Snoozed and completed tasks do not trigger reminders.

## 5. Edge cases and quality
Test DST transitions, offset changes, leap days, month ends, late completion, no due date, browser permission denial, multiple tabs and server/device timezone mismatch. Explain that web reminders require an open tab. Avoid silent provider data loss when a local-only date or recurrence field is removed with a cache.

## 6. Alternatives and trade-offs
Planning is stored separately from due dates to prevent urgency confusion. Browser polling is simple and avoids push infrastructure, but it cannot guarantee delivery with a closed tab. Local recurrence is supported first because upstream provider recurrence semantics differ.

## 7. Assumptions and open questions
- Add Todoist recurrence write-through only after a safe mapping is designed.
- Android parity for repeat and plan controls is incomplete.
- Decide whether web push (service worker + push subscription) is worth the operational cost.
- Establish timezone behaviour for users travelling between devices.

## 8. Revision history
- 2026-11-26 — Initial specification, incorporating A03 and E01–E04.
