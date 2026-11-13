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
