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
| S2 | Info | Attachments are never opened or rendered by the app (no viewer, no download), so hostile HTML/SVG attachments have no execution path. | Item screen offers list, add, delete only | Superseded: attachments now open in a viewer that never renders HTML/SVG and has no WebView (DECISIONS 64) | a5872b6 |
| P1 | High | Opening a large note froze the UI for 3 s: the body was parsed in composition and composed as one item. | gfxinfo + logcat 3,036 ms frame | Fixed | 49b2468 |
| P2 | Med | Saved answers (1,000 notes, 5,500-node graph) were decoded and encoded on the main thread. | logcat 454 ms / 209 ms continuations, 2.5 s SQLite contention | Fixed | 3f7ec85 |
| P3 | Med | Every screen refetched on becoming visible, however fresh; start-up repeated requests. | server log: Notes 10 requests per visit; today/view and sources twice at start | Fixed | a337133 |
| P4 | Med | Typing in the Tasks filter is janky with 2,600 rows (44% janky frames, p90 46 ms); the whole screen recomposes per keystroke (22 ms even when nothing matches). Moving the filtering off the main thread was tried and made it worse, so it was not kept. | gfxinfo while typing | Improved, open: debounced and hoisted (44% to 17% per character); one ~50 ms list frame remains | 107d993 |
| P5 | Med | Archive pages through every item (12 requests of 500 here) to find archived ones: the server has no archived-only filter. | server log | Fixed: `archived_only` (older servers still filtered locally) | b1df3c6 |
| D1 | Med | Tasks list stops at 2,000 rows (server cap) and Notes at 1,000 (app cap); older items are reachable only through Search. The header said "2000 open" for 3,400. | tasks/view `truncated: true` | Tasks: header, tab counts and the banner use the server's `tab_counts` ("Showing the first 2,000 of N"); paging beyond 2,000 still needs a paged tasks view. Notes cap unchanged | b1df3c6 |
| L1 | Med | Bare URLs and `<mailto:>`/`<tel:>` links in bodies were not tappable. | Phone screenshot | Fixed | 78ff675 |
| L2 | Low | `[[wiki links]]` are shown raw, not navigable. | Phone screenshot | Fixed: resolved against saved note titles, else Search | 590f61a |
| R1 | Low | Markdown tables and footnotes are shown as raw text (pipes, `[^1]`). | Phone screenshot | Fixed: tables as a sideways grid, footnotes as a footer list | 590f61a |
| F1 | Med | Attachments cannot be opened, downloaded or previewed (images, PDF, text, etc.); one file per pick, 5 MB limit with a clear message. | Item screen | Fixed: in-app viewer with Open with and Share | a5872b6 |
| F2 | Low | Projects are listed flat (no hierarchy); nested projects cannot be created and projects cannot be moved on Android; rename and archive work. | Projects screen code | Fixed: tree, create inside, move, breadcrumb, full paths | cf8e6ff |
| F3 | Low | The capture sheet lists every project as a chip in one scrolling row (100 here) with no search. | Capture sheet | Fixed: one Project row and a searchable picker, recent first | cf8e6ff |
| F4 | Info | Assignee is not offered (provider-only on the server). | Server API | n/a | - |
| N1 | Low | A `go/<screen>` deep link while an item is open keeps the item on top. | Phone | Fixed: root cause was go/projects not in the allowed set; read-only screens allowed, the item is closed first | 590f61a |
| N2 | Low | "99+" badges cover most of their icon. | Phone screenshot | Fixed: badge anchored at the icon's corner, grows outward | 590f61a |
| O1 | Info | Logcat for the app's pid: no crash, ANR or StrictMode violation; remaining warnings are vendor noise (display/perf monitors, SELinux probes). | `adb logcat -d --pid` | n/a | - |

## Round 4 (viewer, projects, capture picker, newer server contract)

Measured on the phone against a freshly seeded test server built from the current web branch (3,428 open tasks, 157 overdue, 103 projects, 1,000+ notes, 300 attachments). "Before" is the round-3 build and contract.

| Measure | Before | After |
|---|---|---|
| Today, Act now count | 102 rows listed, count 102 (server cap hid 57) | "159 items" (102 + `overdue_hidden` 57) and a "See 57 more in Tasks" row |
| Tasks header and tabs | "2000+ open", tab counts from the 2,000 listed rows | "3428 open", tabs 3428 / 157 / 2 / 503 from `tab_counts`; banner "Showing the first 2000 of 3428" |
| Projects rows | name only | "N open" from `tasks/by-project` (75 ms, 22 KB) |
| Archive refresh | 12 requests, 4.1 MB, 374 ms | 1 request, 491 B, 19 ms (`archived_only`) |
| Notes page (100 rows) | full bodies | 69 KB, previews of at most 280 characters |
| Tasks filter typing, per character | 44% janky, p90 46 ms | 17% janky, p90 34 ms (bursts 8-38%); the remaining cost is one ~50 ms frame composing the newly visible rows; target under 10% not met, still open |
| Open the 250 KB note | (500 KB note, round 3: 9.1% janky) | 8.4% janky over 154 frames |
| Cold start (`TotalTime`) | 632-792 ms | 631-1107 ms (first run after install 1,107) |
| Instrumented suite | 229 | 237, all passing |

Found during the walkthrough and fixed in the same round: the project breadcrumb and pickers were empty in a fresh session because only the Projects screen's counted list was fetched (the shared list now refreshes once per session); typing in the capture sheet's project picker went into the hidden title field (the picker now clears focus when it opens). Test tooling: the server's new 256 KB body limit stopped the seed at its 500 KB note (now 250 KB), and the test server ran from a checkout environment missing a newly added dependency (`linkify-it-py`), which made every note view fail with 500; it now runs from its own environment synced frozen from the checkout's lockfile.

Still open: Tasks paging beyond 2,000 rows (needs a paged tasks view on the server; the app already shows the true counts) and the Notes 1,000 cap; filter typing jank (P4).
