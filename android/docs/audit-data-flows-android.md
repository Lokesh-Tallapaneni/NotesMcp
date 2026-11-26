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
| P4 | Med | Typing in the Tasks filter is janky with 2,600 rows (44% janky frames, p90 46 ms); the whole screen recomposes per keystroke (22 ms even when nothing matches). Moving the filtering off the main thread was tried and made it worse, so it was not kept. | gfxinfo while typing | Open: per-character typing 17% janky, p90 36 ms (bursts 13-31%); the frame that applies the filter composes and lays out ~12 new rows (trace: 31 ms recompose, 30 ms layout, 11.5 ms text layout); row-cost changes measured no gain and were not kept | 107d993 |
| P5 | Med | Archive pages through every item (12 requests of 500 here) to find archived ones: the server has no archived-only filter. | server log | Fixed: `archived_only` (older servers still filtered locally) | b1df3c6 |
| D1 | Med | Tasks list stops at 2,000 rows (server cap) and Notes at 1,000 (app cap); older items are reachable only through Search. The header said "2000 open" for 3,400. | tasks/view `truncated: true` | Fixed: Tasks and Notes page with Load more (N left); counts are the server's | 4325ba3, f36ad62 |
| L1 | Med | Bare URLs and `<mailto:>`/`<tel:>` links in bodies were not tappable. | Phone screenshot | Fixed | 78ff675 |
| L2 | Low | `[[wiki links]]` are shown raw, not navigable. | Phone screenshot | Fixed: resolved against saved note titles, else Search | 590f61a |
| R1 | Low | Markdown tables and footnotes are shown as raw text (pipes, `[^1]`). | Phone screenshot | Fixed: tables as a sideways grid, footnotes as a footer list | 590f61a |
| F1 | Med | Attachments cannot be opened, downloaded or previewed (images, PDF, text, etc.); one file per pick, 5 MB limit with a clear message. | Item screen | Fixed: in-app viewer with Open with and Share | a5872b6 |
| F2 | Low | Projects are listed flat (no hierarchy); nested projects cannot be created and projects cannot be moved on Android; rename and archive work. | Projects screen code | Fixed: tree, create inside, move, breadcrumb, full paths | cf8e6ff |
| F3 | Low | The capture sheet lists every project as a chip in one scrolling row (100 here) with no search. | Capture sheet | Fixed: one Project row and a searchable picker, recent first | cf8e6ff |
| F4 | Info | Assignee is not offered (provider-only on the server). | Server API | Fixed: local assignees (free text), Your name, Assigned to me by name, bulk Assign | 6208f21 |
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

## Round 5 (round-3 contract: paging, archived projects, sibling names, assignees, map)

Server: built from the updated web branch, environment synced from its lockfile, freshly seeded (3,428 open tasks, 1,517 notes, 103 projects, 1,327 tasks with dependencies, 5,544 graph nodes).

| Measure | Before | After |
|---|---|---|
| Tasks beyond 2,000 | not reachable ("2000+" header) | Load more reads +1,000 per tap (offset 2000, 3000; 170 ms, 429 KB a page); kept on later refreshes |
| Notes beyond 1,000 | not reachable | Load more (517 left), pages of 500 with `with_total` |
| Map payload | full graph 1.5 MB | clusters 17 KB, one project 12 KB; linked tasks elsewhere marked |
| Archive | 1 request (`archived_only`) | 1 request |
| Today scroll | 0-1.4% janky | 6.6% janky, p90 16 ms (288 frames) |
| Tasks scroll | 0-1.4% janky | 4.6% janky, p90 14 ms (326 frames) |
| Notes scroll | 0-1.4% janky | 0% janky, p90 7 ms |
| Tasks filter typing | 17% janky, p90 34 ms | 17% per character, p90 36 ms; bursts 13-31% (unchanged; P4 open) |
| Cold start | 631-1,107 ms | 703-941 ms |
| Connect to Today listed | (round 3: about 2.4 s, timed differently) | 4.3 s including UI-dump polling (about 1 s each) |
| Instrumented suite | 237 | 241, all passing |

Same-pattern scan: lists with caps (Archive pages 20 x 500 with `archived_only`; Inbox 100 with full count; Activity has its own paging; Search 50 per query; Projects and Tags follow every page): none needs Load more. Name clashes: tag rename/merge conflicts now show the server's message too (catalog toasts). Remote images: note bodies, attachment markdown previews and row previews share the renderer, so all show links. Pickers: ProjectLabelRuleTest covers every project choice. Not walked on the phone this round (unit/instrumented tests only): restore an archived project (no archived project in the seed), assign from the item page and selection mode, Your name.
