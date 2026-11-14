# Decisions

Short log of toolchain and project choices. Add new entries at the bottom.

1. **Gradle 8.11.1** via the wrapper (`distributionSha256Sum` pinned, `networkTimeout=60000`, `validateDistributionUrl=false`; see README "Network quirk").
2. **AGP 8.7.3**: the latest 8.7.x patch; supports compileSdk 35 and Gradle 8.11.
3. **Kotlin 2.0.21** with the Compose compiler Gradle plugin (`org.jetbrains.kotlin.plugin.compose`), so there is no separate compiler-extension version to track.
4. **Compose BOM 2024.12.01**, using only `runtime`, `foundation`, `ui` and `ui-tooling-preview`. **No Material3 and no material-icons-extended**: the app gets its own design system. The XML window theme is the platform `android:Theme.Material(.Light).NoActionBar`, used only so the window background matches before Compose draws; AppCompat is not a dependency.
5. Also `activity-compose` 1.9.3, `lifecycle-runtime-compose` 2.8.7 and `kotlinx-coroutines-android` 1.9.0.
6. A **version catalog** at `gradle/libs.versions.toml`; a **single module** `:app`.
7. `namespace` = `applicationId` = `app.notesmcp.android`; label "NotesMCP"; **minSdk 26**, **target/compile SDK 35**.
8. **Java 17**: source/target compatibility 17 and `kotlin { jvmToolchain(17) }`. JDK = Android Studio's bundled JBR 17, pinned via `JAVA_HOME` in `tools/env.*`. The system JDK 25 is too new for AGP 8.7.
9. **Release** uses R8 (`isMinifyEnabled`) plus `isShrinkResources`. No signing config yet, so the output is `app-release-unsigned.apk`.
10. **Theme** follows the system: background `#f4f3ef` light / `#141311` dark, ink `#12100e` / `#e5e0d4` (the web app's text tokens). The UI is **edge-to-edge** via `enableEdgeToEdge()` with `safeDrawingPadding()` on the content.
11. **Launcher icon**: placeholder adaptive vector, a white "N" on a dark ink square (`#12100e`), with a monochrome layer for themed icons.
12. **Tests**: JUnit4 JVM tests (`testDebugUnitTest`) and instrumented tests with androidx.test ext-junit, espresso-core and compose `ui-test-junit4` (`ui-test-manifest` as debugImplementation), run on the phone with `connectedDebugAndroidTest`.
13. **Disk**: everything heavy lives on D: (project, `GRADLE_USER_HOME=D:/dev/gradle-home`, `D:/dev/tools`), because C: is nearly full.
14. **Line endings**: `.gitattributes` forces LF (the global `core.autocrlf=true` would otherwise break `gradlew`/`*.sh`); `.bat`/`.ps1` keep CRLF.
15. **No git remote; local commits only.**
16. **Device tests run through `am instrument`, not `connectedDebugAndroidTest`**, on HyperOS. Every install resets `MIUIOP(10021)` (background activity start) to `ignore`, which aborts the test's activity launch. `tools/phone.sh test` installs, grants the op, then instruments. See README.
17. **Heavy builds run on the build server, not this PC.** The PC has about 8 GB and Claude Code killed a local Gradle run for lack of memory. a local script (not part of this repository) syncs the source (never `scripts/`, `.git` or build output) to a work folder on a remote build host, runs Gradle there (JDK 17 and the Android SDK are installed inside that folder, nothing system-wide), and copies reports and APKs back to `build/remote/`. `FORMAT=1` also runs `ktlintFormat` there and copies the formatted sources back. `PHONE_PREBUILT=1 tools/phone.sh test|install|run` installs those APKs, so the phone steps need no local build. Connection details and logs stay in the gitignored `scripts/` folder.
18. **Contract tests** (`ContractTest`) skip unless `NOTESMCP_CONTRACT_URL`, `NOTESMCP_CONTRACT_KEY` and `NOTESMCP_CONTRACT_REVOKED_KEY` are set. To run them on the server against the seeded test server on this PC, tunnel the port from this PC to that host and point the URL at the tunnel; pass the keys in a file, never on the command line.
19. **Detekt treats `@Composable` functions as exempt from `LongMethod` and `CyclomaticComplexMethod`**: declarative layout code is long by nature. All other functions keep the 40-line and 12-branch limits.
20. **Online edits are single-item calls** (`ItemEditor`, `BatchEditor`, `CatalogEditor`, `ChangeReviewer`), each refusing on a pending item, a key that cannot write, or no connection before any request. A batch runs at most four calls at once and re-reads the lists once at the end. The server's `bulk/*` calls are not used (spec 8.2).
21. **Unavailable controls stay visible and dimmed**; a tap on one explains why ("You're offline. This needs a connection" or "This key can only view") instead of doing nothing. Implemented once as `Guarded` in `ui/common`.
22. **Sheets are drawn by the screen, outside any scrolling list** (a sheet drawn inside a lazy list item is sized to that item). `BottomSheet` registers with a `SheetTracker` so the shell hides the add button while one is open.
23. **Server quirk, not worked around:** `today/view.act_now` still lists a task that has just been snoozed, while `nav/counts.today` no longer counts it. The app shows what the server returns. To raise with the server.
24. **Outbox retries** run as a separate delayed job (`outbox-retry`); Retry and a reconnect go through `outbox-run`, so neither waits behind a backoff timer. Runs are serialised by a lock in `OutboxProcessor`.
