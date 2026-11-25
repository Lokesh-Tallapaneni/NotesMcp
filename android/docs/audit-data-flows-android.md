# Data-flows audit (Android)

Method: a throwaway test server seeded through its HTTP API by a deterministic generator (`seed_scale.py`, kept with
the contract-probe tooling outside this repo): 100 projects in 4 levels, 300 tags, 4,000 tasks (Jira-style ids,
markdown bodies 0.2-20 KB with tables, code, task lists and links, due -90..+180 days, about 5% overdue, 15% done),
1,500 notes plus hostile and edge-case notes and one 500 KB note, 800 dependency edges, 300 attachments of 13 types.
The `.audit` debug build was connected with a person key over `adb reverse` and measured on a 120 Hz phone with
`am start -W`, `dumpsys gfxinfo`, `dumpsys meminfo`, logcat for the app's pid and the server's access log.
Comments and assignees are provider-only on the server (a local item refuses them), so a local test server cannot
hold them; they were not measured.

## Headline numbers

| Measure | Before | After |
|---|---|---|
| First sync after Connect (Today drawn) | about 2.4 s | unchanged |
| Cold start (`TotalTime`) | 632-792 ms | 700 ms |
| Hot start | 73-89 ms | unchanged |
| Room database after first sync | 2.8 MB (+0.5 MB WAL) | unchanged |
| Scroll jank, main lists (Today, Tasks, Notes, Inbox, Upcoming, Tree, Map, Activity) | 0-1.4% janky, p90 6-11 ms | unchanged |
| Memory, 5 min of scrolling | PSS 177 -> 312 MB at peak; Java heap back to 18.8 MB when idle (no leak) | unchanged |
| Start-up requests | today/view x2, sources x2 | x1 each |
| Revisit Notes within 30 s | 10 requests (1,000 notes) | 0 |
| Main-thread stalls in logcat | 454 ms and 209 ms continuations, SQLite contention 2.5 s | none over 100 ms |
| Open the 500 KB note | one 3,036 ms frame | no stall; scroll 12.8% -> 9.1% janky |
| Server search (cold / warm) | 0.86 s / 0.07 s | (server) |

## Findings

| ID | Sev | Finding | Evidence | Status | Commit |
|---|---|---|---|---|---|
| S1 | Info | Note bodies cannot run code. No WebView; raw HTML (`<script>`, `onerror`, iframe, SVG script) is drawn as text; only http(s) (now also mailto/tel) links are tappable; `javascript:` and `data:` links show their target as plain text. | Hostile notes created via the API and opened on the phone; unit tests | Pinned by tests | b22e6a2 |
| S2 | Info | Attachments are never opened or rendered by the app (no viewer, no download), so hostile HTML/SVG attachments have no execution path. | Item screen offers list, add, delete only | n/a | - |
| P1 | High | Opening a large note froze the UI for 3 s: the body was parsed in composition and composed as one item. | gfxinfo + logcat 3,036 ms frame | Fixed | 49b2468 |
| P2 | Med | Saved answers (1,000 notes, 5,500-node graph) were decoded and encoded on the main thread. | logcat 454 ms / 209 ms continuations, 2.5 s SQLite contention | Fixed | 3f7ec85 |
| P3 | Med | Every screen refetched on becoming visible, however fresh; start-up repeated requests. | server log: Notes 10 requests per visit; today/view and sources twice at start | Fixed | a337133 |
| P4 | Med | Typing in the Tasks filter is janky with 2,600 rows (44% janky frames, p90 46 ms); the whole screen recomposes per keystroke (22 ms even when nothing matches). Moving the filtering off the main thread was tried and made it worse, so it was not kept. | gfxinfo while typing | Deferred: needs stable/immutable UI state for the list screen | - |
| P5 | Med | Archive pages through every item (12 requests of 500 here) to find archived ones: the server has no archived-only filter. | server log | Deferred: needs a server filter | - |
| D1 | Med | Tasks list stops at 2,000 rows (server cap) and Notes at 1,000 (app cap); older items are reachable only through Search. The header said "2000 open" for 3,400. | tasks/view `truncated: true` | Header fixed ("2000+ open"); caps deferred (needs paging on the server's tasks view) | 7fbe337 |
| L1 | Med | Bare URLs and `<mailto:>`/`<tel:>` links in bodies were not tappable. | Phone screenshot | Fixed | 78ff675 |
| L2 | Low | `[[wiki links]]` are shown raw, not navigable. | Phone screenshot | Deferred: needs title-to-item resolution | - |
| R1 | Low | Markdown tables and footnotes are shown as raw text (pipes, `[^1]`). | Phone screenshot | Deferred: parser has no table support | - |
| F1 | Med | Attachments cannot be opened, downloaded or previewed (images, PDF, text, etc.); one file per pick, 5 MB limit with a clear message. | Item screen | Deferred: product decision (in-app viewer vs. open with another app) | - |
| F2 | Low | Projects are listed flat (no hierarchy); nested projects cannot be created and projects cannot be moved on Android; rename and archive work. | Projects screen code | Deferred: product decision | - |
| F3 | Low | The capture sheet lists every project as a chip in one scrolling row (100 here) with no search. | Capture sheet | Deferred | - |
| F4 | Info | Assignee is not offered (provider-only on the server). | Server API | n/a | - |
| N1 | Low | A `go/<screen>` deep link while an item is open keeps the item on top. | Phone | Deferred | - |
| N2 | Low | "99+" badges cover most of their icon. | Phone screenshot | Deferred | - |
| O1 | Info | Logcat for the app's pid: no crash, ANR or StrictMode violation; remaining warnings are vendor noise (display/perf monitors, SELinux probes). | `adb logcat -d --pid` | n/a | - |
