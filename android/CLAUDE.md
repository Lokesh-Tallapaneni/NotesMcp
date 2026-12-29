# NotesMCP for Android — engineering rules

These rules apply to every line of the Android app and to every agent or person working on it. They exist so the code stays readable, scalable, maintainable and reusable, and so each change is production grade. They sit beside `android-app-spec.md` (what to build); this file says **how**.

Where a rule says **MUST**, it is enforced by a tool or a test, or it is a review blocker. **SHOULD** means follow it unless you write down why not. Anything that cannot be enforced automatically is listed again in the Definition of Done (section 17).

The rules deliberately mirror the server repository's own rules (closest existing pattern first, no speculative abstraction, fail loudly, regression test for every bug) so one team habit covers both codebases.

---

## 1. Principles

1. **Closest pattern first.** Before writing code, find the nearest similar code in this repository and follow it. Do not invent a new pattern when one exists. If you must differ, say why in the commit message.
2. **One reason to change.** Every module, file, class and function has one responsibility.
3. **Data flows one way.** Server → local database → UI. Events flow back up. Nothing else.
4. **The local database is the source of truth for every screen.** Screens never read the network.
5. **Make illegal states unrepresentable.** Use sealed types and data classes, not nullable fields and boolean flags that can contradict each other.
6. **Fail loudly.** No swallowed exceptions, no silent fallbacks, no "best effort" writes. Errors become typed values that reach the UI.
7. **Smallest design that works.** No feature, parameter or abstraction that nothing uses yet. Extract shared code only when two places already need it.
8. **Tokens, not literals.** Colours, sizes, durations, strings and icons come from the design system and resources.
9. **Every rule in the spec's offline contract has a test.** Positive and negative.
10. **Evidence over claims.** Done means built, tested, run on the phone and compared with the web. Not "should work".

---

## 2. Project structure

Single Gradle module `:app` at first (faster builds, less ceremony). Organise **by feature inside layers**, so a feature's code is easy to find and delete.

```
app/src/main/kotlin/app/notesmcp/android/
  core/            // cross-cutting, no feature knowledge
    connectivity/  // Online / Offline monitor
    secure/        // key and server-URL storage
    time/          // Clock, formatting helpers
    result/        // AppResult, AppError (typed errors)
    logging/       // the only place that logs
    dispatchers/   // injected coroutine dispatchers
  data/
    remote/        // API client, DTOs, error mapping   (knows HTTP, nothing else)
    local/         // Room database, DAOs, entities     (knows SQLite, nothing else)
    sync/          // pull per screen, reconcile into Room
    outbox/        // queued creates, replay worker
    repository/    // the ONLY thing the UI layer talks to
    mapper/        // DTO ↔ entity ↔ domain mappers
  domain/          // pure Kotlin: models, status rules, parsers; no Android imports
  ui/
    designsystem/  // tokens, theme, icons, components (no feature knowledge)
    navigation/
    feature/<name>/   // one folder per screen: Screen, ViewModel, UiState, UiEvent, previews
    common/        // small reusable composables shared by 2+ features
  di/              // wiring only
```

Dependency direction, **enforced by an architecture test** (section 14):

```
ui  →  data.repository  →  data.remote | data.local | data.sync | data.outbox
ui  →  domain
data →  domain
core  ←  everyone (core depends on nothing else in the app)
domain depends on nothing in the app except core.result
```

- `ui` MUST NOT import `data.remote`, `data.local` or any DTO / entity.
- `domain` MUST NOT import `android.*`, Compose, Room, or any network type.
- `data.remote` and `data.local` MUST NOT import each other; only repositories and the sync engine coordinate them.
- `designsystem` MUST NOT import any `feature`, `data` or `domain` class.
- No cyclic dependencies between packages.
- Move to a multi-module build only when build time or ownership demands it, and then along these exact seams (`:core`, `:domain`, `:data`, `:designsystem`, `:feature-*`). The package layout above is already the future module layout.

---

## 3. Readability

- **Names say what, not how.** `TasksViewModel`, `OutboxWorker`, `StatusIcon`, `ConnectivityMonitor`. Functions are verbs (`refreshTasks`, `enqueueCreate`). Booleans read as predicates (`isOffline`, `hasPending`). No Hungarian prefixes, no `Manager`/`Helper`/`Util`/`Impl` unless there is a real second implementation.
- **Size limits:** functions ≤ 40 lines, files ≤ 300 lines, classes ≤ 250 lines, parameters ≤ 6 (use a data class beyond that), nesting ≤ 3, cyclomatic complexity ≤ 12. detekt enforces them for plain functions and classes; it skips composables for length, parameters and complexity (they are laid out, not branched), so keep a composable short by hand and split it at layout boundaries. File length is held by `FileSizeTest`: a new file over 300 lines fails, and the files already over it are listed there until they are split at a real boundary (never just to hit the number).
- **Comments are rare and explain why**, one line, never what the code obviously does. No task history, no ticket narration, no commented-out code, **no TODO comments** (open a note in `docs/backlog.md` instead).
- **KDoc** (one line) on every public class and function in `core`, `domain`, `data.repository` and `designsystem`. Not needed on private code or composable screens.
- **Early returns** over deep nesting. **`when` over long `if` chains.** Prefer immutable `val`, `List`/`Map` (read-only), `data class`.
- **No magic values.** A number or string with meaning is a named constant in the owning file.
- **Formatting is automatic.** ktlint (official Kotlin style) runs in `tools/check.sh`; never hand-format or argue about style.
- **One public thing per file** is the default; small private helpers may share the file with the thing they serve.
- **Order inside a file:** constants, public API, internal, private; previews last.

---

## 4. Architecture rules

### 4.1 Unidirectional data flow in the UI layer
Each screen has exactly:

- `UiState` — one immutable data class (or sealed interface) describing everything drawn.
- `UiEvent` — a sealed interface of things the user can do.
- `ViewModel` — exposes `val state: StateFlow<UiState>` and `fun onEvent(UiEvent)`. One-off effects (navigate, show snackbar) go through a `Channel`/`SharedFlow` of `UiEffect`, never through state.
- `Screen` composable — a **stateless** function `(state, onEvent)` plus a thin stateful wrapper that collects the flow. Previews call the stateless one.

A `UiState` for any list screen is a sealed type that covers **every** state the spec lists: `Loading`, `Content(...)`, `Empty`, `Error(AppError)`, and the offline/pending flags inside `Content`. A screen that cannot be drawn in all of them in a preview is incomplete.

### 4.2 Repositories
- Return `Flow<T>` for data that changes (read from Room) and `suspend` functions returning `AppResult<T>` for actions.
- Hide where data came from. The UI never knows whether a row was cached or fresh, except through explicit fields such as `syncedAt` and `isPending`.
- A repository never exposes DTOs or Room entities. It returns domain models.

### 4.3 Models and mapping
Three model families, never mixed:
- **DTO** (`data.remote`): mirrors JSON exactly; `@Serializable`; nullable where the server is nullable.
- **Entity** (`data.local`): Room table shape, including local-only columns such as `pending`.
- **Domain** (`domain`): what the app reasons about; no serialisation annotations.
Mappers live in `data.mapper` and are pure functions with tests. A mapper MUST NOT silently default a missing required field; it returns an error instead (fail loudly).

### 4.4 Dependency injection
Constructor injection only. A class receives what it needs; it never reaches for a singleton, a `Context` lookup, or a service locator. Wiring happens once in `di/`. Android framework objects (`Context`, `WorkManager`, `ConnectivityManager`) are wrapped behind small interfaces so the logic can be tested without Android.

### 4.5 Time, randomness and I/O are injected
`Clock`, `IdGenerator` (UUIDs for idempotency keys), and `Dispatchers` are interfaces passed in. Code that calls `System.currentTimeMillis()`, `UUID.randomUUID()` or `Dispatchers.IO` directly is rejected by detekt.

---

## 5. Error handling

- One error model: `sealed interface AppError` with the cases of the spec's Appendix D (error handling table): `Offline`, `ServerUnreachable`, `Unauthorized`, `Forbidden(needed, actual)`, `HeldByRule(rule)`, `ReadOnlyItem`, `NotFound`, `RouteMissing`, `Conflict(message)`, `Blocked(blockerIds)`, `Cycle`, `Validation(field, reason)`, `TooLarge(limit)`, `RateLimited(retryAfter)`, `Server(code)`, `Unknown(cause)`. A 403 is not always about scope and a 404 is not always "gone", so map by the body's `code` first. Mapped from HTTP and exceptions in exactly one place (`data.remote`).
- Actions return `AppResult<T>` (`Success`/`Failure(AppError)`); they do not throw for expected failures. Exceptions are for bugs.
- **MUST NOT** catch `Throwable`/`Exception` just to hide it. Catch the narrowest type, log once at the boundary where it is first handled, then translate or rethrow. Always preserve the cause.
- **CancellationException MUST be rethrown**, never swallowed, in every `try/catch` inside a coroutine.
- User-facing messages come from `strings.xml` keyed by error type, written in plain words (spec section 5.1, 8). A raw exception message is never shown.
- Validation happens at boundaries (user input, API responses, deep links, shared text) and returns a typed error; code deeper in does not re-validate defensively.

---

## 6. Coroutines and concurrency

- **No `GlobalScope`.** Work runs in `viewModelScope`, a repository-owned scope with a `SupervisorJob`, or WorkManager.
- Structured concurrency: a function that launches work either owns its scope or accepts a `CoroutineScope`.
- Dispatchers are injected. Room and the network library already move work off the main thread; do not wrap them in `withContext(Dispatchers.IO)` out of habit.
- **Never block**: no `runBlocking` outside tests, no `Thread.sleep`, no disk or network on the main thread (StrictMode is on in debug builds and fails the run on a violation).
- Collect flows with lifecycle awareness (`collectAsStateWithLifecycle`).
- Shared mutable state lives behind a single owner (a `StateFlow` in one class, or a Room table). No `var` shared between coroutines without a `Mutex`.
- Timeouts are explicit on every network call (connect 10 s, read 30 s, call 45 s) and are constants in `data.remote`.

---

## 7. Compose rules

- **Stateless by default.** Hoist state to the caller; a composable takes values and lambdas.
- **Modifier convention.** First optional parameter is `modifier: Modifier = Modifier`, applied to the root element only.
- **No business logic or I/O in composables**, no `remember` for data that should survive rotation (that is the ViewModel's job), no side effects outside `LaunchedEffect`/`DisposableEffect`.
- **Stable inputs.** Use immutable data classes and `kotlinx.collections.immutable` (or `@Immutable`/`@Stable`) for list parameters; check recomposition with the Compose compiler reports for any list screen.
- **Lazy lists** always have `key` (the item id) and `contentType`; never `Column` + `forEach` for unbounded data.
- Avoid allocations in composition (no `listOf(...)` or lambdas that capture changing values in hot paths; use `remember` or stable method references).
- **Every reusable composable has a `@Preview`** covering light and dark, and, where meaningful, compact and expanded widths, plus every state (loading, empty, error, offline, pending, long text, 200% font).
- **Navigation** uses one typed route definition; screens receive ids, not objects.
- **No hardcoded text, colours, dp or sp values inside feature code.** Use `AppTheme` tokens (section 8) and string resources. Detekt custom rules and a lint check fail the build on `Color(0x…)` and `Text("literal")`; `NoLiteralDpTest` fails on a non-zero `.dp` literal outside `designsystem` (named constants too, which detekt's MagicNumber lets through), so a new size is a `Sizes` token.

---

## 8. Design system rules (reuse starts here)

The design system is the only place visual decisions are made.

- **Tokens** (`designsystem/tokens`): colour roles (light and dark, the exact values in spec 11.1), type scale (12/13/14/16/20/28 sp; nothing smaller), spacing (4 dp grid), radii (6 dp, 10 dp), motion (120/180/240/600 ms, one easing curve), elevation (one menu/sheet shadow), touch size (48 dp).
- **Components** (`designsystem/components`): `StatusIcon`, `SourceTag`, `AppButton` (default, primary, quiet), `SegmentedControl`, `TabStrip`, `Chip`, `AppSwitch`, `AppCheckbox`, `AppTextField`, `ListRow`, `Panel`, `ProgressBar`, `BarChart`, `Skeleton`, `Snackbar`, `BottomSheet`, `AppDialog`, `Banner`, `EmptyState`, `PendingBadge`, `Avatar`.
- **Adding a component:** first build the second use; if two features need the same thing, it moves here with previews and a gallery entry. A component takes a **small** parameter list and no feature types.
- **Variants over copies.** A new look is a variant parameter on the component, not a duplicated composable.
- **Component gallery screen** (debug build only) shows every component in every state in light and dark; it is the visual regression source and the thing compared against the web.
- **State is never colour alone:** every status renders an icon *and* words (spec 11.1).
- **Motion lives in tokens.** Features reference `Motion.Fast/Base/Slow` and the shared easing; they never write their own durations. Respect the system "remove animations" setting through one helper (`rememberReduceMotion()`), keeping colour and opacity changes (spec 11.5).
- **A chosen tab or segment is shown by one sliding mark** (`TabIndicator`, `SegmentThumb`: a graphics-layer transform, placed without animation the first time, snapping under reduced motion); a tab change also slides its list a few dp the way the web does (`LocalTabSlide`). `SlidingIndicatorTest` covers both.
- **The emulator on the build machine is a second opinion, not the authority.** `ConnectScreenTest` has two tests (`malformedAddressIsSaidPlainly`, `theConnectButtonDoesNotMoveWhenTheChecklistAndErrorAppear`) that fail there and pass on the phone; they failed the same way before the 2026-11-29 motion work, so a failure there needs the phone to settle it.
- **A screen keeps where it was.** Each top-level screen and each opened page is composed under its own saved state (`TopLevelHost`, `SaveableStateProvider` in `AppRoot`), so going back or switching menus returns to the same scroll position and filters; a popped page is dropped after its exit so reopening it starts fresh. `NavMotionTest` covers the switch.
- **The bottom bar shows the chosen place with one pill that slides** (`SlidingChip`, shared with the segment thumb; measured before the padding so it surrounds the icon), icon and label colours ease, and the screens fade with a slight slide along the bar order. Reduced motion snaps the pill and only fades the screens.
- **A dialog fades and scales in (94% to 100%) and out shorter**; Cancel, back and a tap outside play the exit, then report. A confirming action closes at once. `LocalCloseDialog` lets a dialog's own buttons use the exit. Sheets already slide; the search bar opens from the icon side (`revealFromEnd`).
- **Anything drawn on a Canvas is sized in dp and scaled by density**, and a box that holds text is as tall as the text (measured), so large system fonts and dense screens never push text out of its box (`GraphGeometry`; the Map graph also opens fitted to the screen width).
- **A link can be held to copy it.** Rich text copies a web, mail or phone address on long press (`copyLinkOnLongPress`, watched before the text's own tap so a quick tap still opens it and the release never does); in-app links (wiki, attachment) have no address and are not copied. `LinkLongPressTest`, `LinkCopyTest`.
- **Every list refreshes when it comes on screen** if its data is older than `FRESH_ENOUGH_MS` (30 s), and can be pulled down to refresh; a refresh that fails keeps what is shown and says why. The paged Tree does the same (`TreeViewModel.refresh`, `refreshIfStale`, a Refresh button).
- **The Map has a List and a Graph view** (`GraphCanvas`, laid out by `GraphLayouts`: blockers left, the tasks they hold up to the right; drag, pinch, tap to open). The list stays the accessible form. The web Map still shows dependency columns only: the graph is Android-first because pan and zoom suit the phone, and the web needs a pointer-friendly layout of its own (recorded here as the reason it is not in the same piece of work).
- **Icons** are our vector drawables only. No icon library dependency.
- **Fonts** are bundled (Inter, JetBrains Mono); the app never fetches fonts.

---

## 8a. UI consistency rules (shared with the web app)

The same rules are in the NotesMCP web repo's `CLAUDE.md`. A change to one of these patterns lands on both surfaces in the same piece of work, or the report says why not. Evidence and decisions: the web repo's `claudedocs/design-intent.md` and `claudedocs/ui-declutter-plan.md`; Android decisions are in `docs/DECISIONS.md` (entry 62).

- **Rows show only what differs from the default.** The source tag appears only with two or more sources (`LocalSourceCount`). A row shows at most two tags then "+n" (`TaskSummary.toRowContent`); Today rows show none. Due or overdue text comes first and is never what gets truncated.
- **Nothing empty is drawn as a section.** A group with no content is not rendered; a screen with nothing shows one empty state. No header plus a muted "nothing here" line.
- **Titles are plain text.** Row titles and their spoken text come from `Markdown.plainTitle()` (done in the mappers), never the raw title.
- **Change history is sentences.** Use `ChangeSentences` (never field names, `__created__`, ISO timestamps or `old -> new`). A new field gets a sentence and a unit test.
- **Toasts name the action and the item** ("Completed: <title>", "Added to Inbox") and keep Undo; a new toast replaces the previous one. No "1 item updated".
- **One primary add per screen, and it never covers content.** The + button is hidden on item, search, projects and tags (they have their own New button), map, insights, sources, settings, agents, activity and archive; lists pad by `Sizes.fabClearance`.
- **First screen:** the first list row starts in the top third on a phone; tab strips are one line (scroll sideways, never wrap); a screen header carries at most search plus one filter control.
- **Phone navigation** is up to four chosen tabs + Menu, the same choice as the web phone bar (`/settings/phone-tabs`, kept in the Menu's order; Today, Inbox, Tasks, Notes until changed). Hold the bar or use Settings to choose; Menu lists every screen not on the bar; Search is a header icon.
- **Shell layout:** a bottom or side bar must not use `fillMaxHeight` inside a column that measures it first (it swallows the content area); give each item a minimum height and let the bar wrap its items.
- **Large text:** titles may use two lines; labels in bars stay one line with a fixed weight; test at font scale 1.6.
- **A filter or reload never moves the rows.** A notice that depends on the data (the cut-off note on Tasks) sits below the list next to Load more, never above it; a header keeps one position whatever its count text says (`ListScreensTest.theCutOffNoticeSitsBelowTheRowsSoFilteringNeverMovesThem`).
- **A picture on its own line in a note is drawn, never fetched by the phone from a third party.** `MarkdownBlock.Image` loads through `AttachmentFiles.noteImage` (the server's `/api/v1/media` or `attachment:<id>`), sized by `decodeImage`; if it cannot load it shows as a link. Same behaviour as the web (`MarkdownImagesTest`). `[name](attachment:<id>)` in text opens the attachment viewer (`LocalAttachmentLinks`); the link text is the file name, and a file whose name says nothing is told apart by its first bytes (`AttachmentKinds.sniff`), never by guessing from content that could run.
- **Records are read and written on the phone, but the phone never validates them.** Menu › Records (types by project, a type's first 100 rows, one record), a Records group in Search, all through `RecordsRepository`; a row shows its title and two values, a long type says "Showing n of total" below the list. Add and Edit open `RecordFormRoute`, one input per field of the type's definition (`GET /api/v1/record-types`), sent through `RecordEditor` to `POST /api/v1/records`; a refused write comes back as `AppError.RecordRejected` and `RecordSentences` says each rule in the web's words under its field. Do not add client-side rules: the server is the only judge. An edit sends only the fields the person changed (`RecordForm.changed`), so a stored value the form cannot show is never rewritten. Typed values survive the app being killed (`RecordDraft`), and every way out of the form asks before losing them: its own Back and Cancel, and a tab, Menu, another row or a link through `UnsavedForms`. Online only, write key required. Defining types stays on the web and MCP (R14 in the web repo's `claudedocs/ui-declutter-plan.md`).
- **Same event, same words on both surfaces.** Change the Android string and the web helper together.
- **Projects are shown by full path in every picker.** Choose a project with `ProjectPicker`; rows, paths and breadcrumbs are labelled by `ProjectTree.label` ("Payments / Ledger / Refunds"), never by the bare name. Enforced by `ProjectLabelRuleTest`.

## 9. Data layer rules

### 9.1 Local database (Room)
- Every query is a DAO method with a name that says what it returns (`observeOpenTasks`, `getPendingOutbox`). No raw `SELECT` in repositories.
- Lists use `Flow` and are paged or limited; never load unbounded rows into memory.
- Transactions (`@Transaction`) wrap every multi-statement change, especially refresh-reconcile (spec 7.3), so a screen never sees a half-updated set.
- Migrations are written and tested for every schema change (export schemas to `app/schemas/`; a test opens each old version and migrates). `fallbackToDestructiveMigration` is **forbidden**.
- Pending rows (`pending = true`) are never modified by a refresh. This is a unit-tested invariant.

### 9.2 Remote
- One HTTP client, configured once (timeouts, headers, JSON, logging without secrets).
- Base URL is data, supplied at runtime from the secure store; it is never a build constant.
- One function per endpoint, returning a DTO or an `AppError`. No endpoint knowledge outside `data.remote`.
- Responses are parsed leniently only for **unknown extra fields**; unexpected shape in a **required** field is an error, not a default.
- Never log request or response bodies at INFO or above; never log the key or any `Authorization` header.

### 9.3 Sync
- A refresh is a transaction: fetch → map → reconcile → record `syncedAt`. Failure leaves the previous data intact and records `lastError`.
- Reconcile per scope (spec 7.3); a missing row is removed only when the endpoint is authoritative for that scope.
- Refresh triggers are centralised (`SyncScheduler`); screens request "refresh X", they do not decide cadence.
- Sync code has no UI knowledge and no Android knowledge beyond interfaces.

### 9.4 Outbox (offline creates) — invariants
These are tested properties, not guidelines.
1. A queued action is written to Room **before** any attempt to send it.
2. Every queued create has an idempotency key generated **at enqueue time** and reused on every retry.
3. Actions are sent in order; an action that depends on another waits for it.
4. A response lost in transit never produces a duplicate (same key → same server item).
5. A failed action is never dropped: it becomes `needs_attention` with the reason, or stays pending for retry.
6. The queue survives process death and reboot.
7. Temporary ids are replaced by real ids in every referencing row in one transaction.
8. Signing out with pending actions requires confirmation.

### 9.5 Accounts
An account is one server plus this phone's key for it; the phone holds up to five. `AppContainer` owns what belongs to the phone (lock, theme, HTTP client); one `AccountContainer` per account owns its session, database, API client, network watcher, sync, outbox and files.
- **Nothing mixes.** Everything that names a server, a key, a row, a file or a notification comes from that account's container. A worker or a receiver goes by the account id it carries, never by "the open account".
- The open account is the UI's key, and `RootStores` keeps each account's view models until it signs out: work started for one account ends in that account even after a switch, and typed text is there on return.
- The same server is the same account: `instance_id` decides, else the address. Connecting again updates its key.
- Signing out touches one account only. Its files are deleted at the next start, when nothing holds its database open.

---

## 10. Offline and connectivity rules

- Every action that changes an existing thing checks connectivity **in the repository**, not in the composable, and returns `AppError.Offline` when not allowed. The UI additionally disables the control, but the repository is the authority (a stale UI can never write offline).
- Allowed offline: reads, creating new tasks/notes/projects/tags, editing or discarding **pending** items. Everything else follows spec section 8.
- Connectivity is observed through one `ConnectivityMonitor`; no other class talks to `ConnectivityManager`.
- "Online" means the **server answered**, not just that a network exists (spec section 6).

---

## 11. Security and privacy

- The API key is stored only in Keystore-backed encrypted storage; it is held in memory only as long as needed, never put in a `Bundle`, `Intent`, log, crash report, screenshot or backup. `allowBackup="false"`.
- Plain HTTP only for private addresses (spec 5.2), enforced in one place with a unit test table of allowed and refused hosts.
- No analytics, no third-party SDKs, no network call except to the user's server.
- Deep links and shared text are untrusted input: validate before use.
- Logs go through `core.logging`; release builds log WARN and above and never include user content.
- Sign out wipes key, database, queue and cached files.
- Dependency additions are reviewed for size and trust (section 15).

---

## 12. Performance and size budgets

Checked by scripts, failing the check when exceeded:

| Budget | Limit |
|---|---|
| Release APK/AAB download size | ≤ 10 MB (alert at 8 MB) |
| Cold start to first saved-data frame | ≤ 1 s on the test phone (measured, baseline profile in place) |
| 2000-row Tasks list scroll | no dropped-frame spikes in a macrobenchmark |
| Method count / dependencies | every new dependency justified in `docs/DECISIONS.md` with its size cost |

Rules: lists paged or lazily composed; images loaded on demand with size limits; no work in `Application.onCreate` beyond essentials (defer to background); a baseline profile is generated and committed; R8 full mode with keep rules kept minimal and each one commented with why.

---

## 13. Accessibility, localisation, responsiveness

- Every interactive element has a role and label; every icon-only control has a content description; touch targets ≥ 48 dp.
- Contrast ≥ 4.5:1 in both themes (a unit test computes it from the tokens).
- All user-visible text is in `strings.xml`; plurals use `plurals`; dates and numbers are locale formatted; layouts work right-to-left.
- Text scales to 200% without clipping (previews and a UI test at that scale for every screen).
- Layouts adapt by **window size class** (compact / medium / expanded) from one set of composables, not by device checks. Every screen has previews at all three.
- Respect the system reduced-motion and dark-mode settings.

---

## 14. Testing rules

### 14.1 What must be tested
| Layer | Test type | Notes |
|---|---|---|
| `domain` | JVM unit tests | Status rules, parsers (quick-add dates/tags/priority), snippet and Markdown helpers, URL normalisation and host rules |
| `data.mapper` | JVM unit tests with **real fixtures** | Load the captured server JSON from `fixtures/`; one test per DTO; missing-field cases |
| `data.local` | Instrumented Room tests (on the phone or an in-memory DB) | Queries, transactions, migrations |
| `data.remote` | JVM tests against a mock web server **and** contract tests against the real seeded server | Error mapping for 401/403/404/409/422/429/5xx, timeouts |
| `data.sync` / `data.outbox` | JVM tests with fakes | The invariants in 9.4, reconciliation, ordering, retry, temp-id remap |
| ViewModels | JVM tests with fake repositories | Every `UiEvent` → expected `UiState`; every error state |
| Composables | Compose UI tests + screenshot tests | Loading, empty, error, offline, pending, long text, 200% font; light/dark; compact/expanded |
| Whole app | Instrumented flows on the real phone | Connect → read offline → create offline → reconnect → queue sent; each spec rule |

### 14.2 How to test
- **Fakes over mocks.** Write small fake implementations of repository and connectivity interfaces. Mock only what you do not own (Android framework objects, the HTTP server), at the boundary.
- Test names state behaviour: `createWhileOffline_isQueuedWithPendingBadge`.
- **Every bug fix gets a regression test that fails before the fix.**
- **Every spec rule gets a positive and a negative test** (the offline table, the HTTP/private-host rule, scope handling).
- Parametrise input variations; no loops inside tests; one behaviour per test.
- Tests are deterministic: injected clock and id generator, no real sleeps, no network except the seeded test server in contract tests.
- A test is never deleted or skipped to make a change pass.
- Coverage is a signal, not a target; behaviour coverage matters. New code ships with its tests in the same commit.

### 14.3 Architecture tests
A test (Konsist or equivalent, run in unit tests) fails the build when: `ui` imports `data.remote`/`data.local`; `domain` imports Android or Compose; `designsystem` imports a feature; a package cycle appears; a class named `*ViewModel` exposes a mutable flow; a composable uses a literal colour, dp/sp or string outside `designsystem`/previews; `GlobalScope`, `runBlocking` (outside tests), `Thread.sleep`, `System.currentTimeMillis`, `UUID.randomUUID` or `Log.*` appear in production code.

---

## 15. Dependencies and build

- **Version catalog** (`gradle/libs.versions.toml`) is the only place versions live. No dynamic versions (`+`, `latest`). Lockfile or dependency verification on.
- **Justify every dependency** in `docs/DECISIONS.md` (what, why, size cost, alternative). Default answer to a new library is no; prefer a small function.
- Allowed core set: Compose (foundation/ui/runtime), activity-compose, lifecycle, coroutines, Room, WorkManager, DataStore, one HTTP client, kotlinx.serialization, Coil (attachments only), Tink or AndroidX security for key storage, a small DI helper if used. Material 3, icon libraries, analytics and ad SDKs are **not** allowed.
- Warnings are errors in CI (`allWarningsAsErrors`), except where a documented, narrow suppression exists.
- Build types: `debug` (StrictMode, gallery, verbose logs), `release` (R8, no debug code). Debug-only code lives in `src/debug`.
- No secrets, keys or server URLs in the repository; the test server credentials are generated at runtime.

---

## 16. Source control and process

- **Changes reach `main` through a pull request.** Never push to `main` directly; see `CONTRIBUTING.md` in the repository root.
- Branch per task (`feat/…`, `fix/…`, `chore/…`); open the pull request after the gate passes.
- **Small commits**, each building and passing tests. Message: short imperative subject, then why. Trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Banned subjects: "fix", "update", "changes".
- A commit that changes behaviour updates the docs (`README.md`, `docs/`) in the same commit.
- Check `git status` before starting and before committing; review `git diff` before staging; never `git add -A` blindly (build outputs are ignored, but check).
- **One gate command**: `tools/check.sh` runs ktlint, detekt, Android Lint, unit tests, architecture tests and the size/budget checks. A change is not done until it passes. A second command, `tools/phone.sh test`, runs the instrumented tests on the device.
- No `--no-verify`, no skipping hooks, no disabling a rule to get green; fix the cause.

---

## 17. Definition of done (every task)

A task is done only when **all** of these are true, and the report says so with evidence:

1. It does what the spec says, including every state (loading, empty, error, offline, pending).
2. `tools/check.sh` passes with no new warnings.
3. New and changed behaviour has tests (positive and negative); bug fixes have a regression test.
4. It builds, installs and **runs on the real phone**; the agent looked at the screenshot (`tools/phone.sh shot`) and compared it to the matching web board or screen at the correct width and theme.
5. It works in light and dark, at compact width on the phone, and (when applicable) at medium and expanded widths in previews.
6. Offline behaviour was exercised (airplane mode or a stopped server) and matches spec section 8.
7. Accessibility checked: labels, touch size, 200% text.
8. Motion uses tokens and respects reduced motion.
9. No literal colours/sizes/strings, no TODOs, no dead code, no unused dependencies.
10. Public API is documented; `docs/DECISIONS.md` updated for any new dependency or pattern.
11. Committed locally with a meaningful message. Nothing pushed.

---

## 18. Rules for parallel agents

Many agents will work on this app. These rules prevent them from breaking each other.

1. **Ownership by package.** Each task names the packages an agent owns. An agent edits only its own packages and the shared files it was explicitly given. Anything else is requested from the coordinator, not edited.
2. **Shared files** (`libs.versions.toml`, `AppDatabase`, the navigation graph, `di/`) are changed in small, separate commits by whoever needs the change, rebasing first; conflicts are resolved by keeping both sides' intent, never by discarding the other agent's work.
3. **Worktrees for parallel work.** Parallel agents work in separate `git worktree`s on their own branches with their own build directories. The coordinator merges to `main`.
4. **The phone is a shared single resource.** Only one agent installs or runs tests on it at a time, using a lock (`tools/phone.sh` takes a lock file and waits). A worktree build uses an `applicationIdSuffix` for its debug build so installs never overwrite each other.
5. **The test server is shared and read-mostly.** Use `tools/test-server.sh`; data created by one agent's tests must be cleaned up or use the `--fresh` flag on a private port.
6. **Disk discipline.** C: is almost full. Everything heavy (Gradle home, builds, worktrees, screenshots) stays on D:. Clean build outputs of finished worktrees.
7. **Report with evidence.** Each agent ends with: what changed (files/packages), commands run and results, screenshots viewed and what they showed, tests added, and any rule it could not meet and why. "It should work" is not a report.
8. **Do not guess about the server.** Use `fixtures/` and `server-contract.md`; if the server disagrees with the spec, record it in `RISKS.md` rather than coding around it silently.
9. **No scope creep.** Build what the milestone asks. Note good ideas in `docs/backlog.md`.
10. **Stop and report** on any blocker that needs the user (a phone toggle, a permission, an ambiguous decision) instead of looping.

---

## 19. Reviewer checklist (use on every change)

- [ ] Layer boundaries respected (no `ui` → `data.remote/local`; no Android in `domain`).
- [ ] UiState/UiEvent shape; screen drawable in every state from previews.
- [ ] No business logic in composables; no I/O on the main thread.
- [ ] Errors typed and surfaced; no swallowed exceptions; `CancellationException` rethrown.
- [ ] Offline rule enforced in the repository, not only in the UI.
- [ ] Outbox invariants unaffected (idempotency key, order, no drops).
- [ ] Tokens and strings used; no literals.
- [ ] Reuse: did this duplicate a component or helper that already exists?
- [ ] Tests: positive and negative, deterministic, fakes not mocks.
- [ ] Size/complexity limits respected; names clear; comments explain why.
- [ ] Dependency added? Justified in `DECISIONS.md`.
- [ ] Evidence of phone run and web comparison in the report.
