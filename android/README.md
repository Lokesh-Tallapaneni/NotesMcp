# NotesMCP Android

Offline-first thin Android client for the NotesMCP server. The spec is in [docs/spec.md](docs/spec.md) and the build choices are in [docs/DECISIONS.md](docs/DECISIONS.md).
Current state: a skeleton that shows a centred "NotesMCP" label. No features yet.

> **Rule: this repo has no remote. Local commits only. Never add a remote or push.**

## Toolchain (this machine)

| Piece | Version / location |
|---|---|
| JDK | Android Studio JBR 17.0.7: `C:\Program Files\Android\Android Studio\jbr` (the system JDK 25 is too new; never use it) |
| Gradle | 8.11.1 via `./gradlew` (distribution cached in `D:/dev/gradle-home/wrapper/dists`) |
| AGP / Kotlin | 8.7.3 / 2.0.21 (+ Compose compiler plugin) |
| Compose BOM | 2024.12.01 (runtime, foundation, ui; no Material3) |
| SDK | `%LOCALAPPDATA%\Android\Sdk`, compileSdk/targetSdk 35, minSdk 26 |
| Gradle user home | `D:/dev/gradle-home` |

`tools/env.sh` (Git Bash) and `tools/env.ps1` (PowerShell) set `JAVA_HOME`, `ANDROID_HOME`, `GRADLE_USER_HOME` and put `platform-tools` (adb) on `PATH`. **Always load one of them before running `./gradlew` directly.** `tools/phone.sh` loads `env.sh` itself.

## One-command loop (Git Bash, from the repo root)

```bash
tools/phone.sh run <name>      # assembleDebug + adb install -r + launch + 2 s + build/screenshots/<name>.png
tools/phone.sh shot <name>     # screenshot only
tools/phone.sh test            # instrumented tests on the phone (installDebug + installDebugAndroidTest + am instrument; see Xiaomi notes)
tools/phone.sh logcat [N]      # last N (default 200) log lines for the app's pid
tools/phone.sh install | uninstall | devices
tools/phone.sh reverse         # adb reverse tcp:8765 tcp:8765

source tools/env.sh && ./gradlew assembleDebug testDebugUnitTest   # build + JVM tests, no phone
source tools/env.sh && ./gradlew assembleRelease                   # R8-minified, unsigned
```

PowerShell: `. .\tools\env.ps1; .\gradlew.bat assembleDebug`.
With more than one device attached, `export ANDROID_SERIAL=<serial printed by tools/phone.sh devices>` first.

## Reaching the laptop server from the phone

Run the server on the laptop (`uv run notesmcp --web`, which listens on 127.0.0.1:8765), then `tools/phone.sh reverse`.
The phone's `http://localhost:8765` is then tunnelled over USB to the laptop. The mapping is lost when the cable is unplugged or adb restarts, so re-run it then. Cleartext HTTP to localhost will need a network-security config once networking is added.

## Phone: a Xiaomi device on HyperOS 2.0, Android 15 (what actually happened)

- Developer options → **"Install via USB"** (`persist.security.adbinstall=1`) and **"USB debugging (Security settings)"** (`persist.security.adbinput=1`) were already ON.
- Even with those on, **every `adb install` shows an on-device confirmation dialog** (`com.miui.securitycenter/com.miui.permcenter.install.AdbInstallActivity`). If nobody taps "Install" within about 15 s, adb fails with:
  `Failure [INSTALL_FAILED_USER_RESTRICTED: Install canceled by user]`.
  `phone.sh install` recognises this error and prints a hint. Keep the phone unlocked and tap Install. Tests install two APKs (app + test), so they can prompt twice. The first install hit the 15 s timeout; later installs went through.
- **`./gradlew connectedDebugAndroidTest` hangs on this phone.** HyperOS's per-app op `MIUIOP(10021)` ("Open new windows while running in the background", under Settings > Apps > NotesMCP > Other permissions) defaults to `ignore`. It blocks the activity launch that `ActivityScenario` / `createAndroidComposeRule` makes from the instrumentation process. The system log shows `START u0 ... MainActivity ... result code=102` (START_ABORTED), and the test then waits forever.
  `adb shell cmd appops set app.notesmcp.android 10021 allow` fixes it, but **every (re)install resets the op to `ignore`**, and the Gradle task reinstalls right before instrumenting. Granting it beforehand was verified not to help.
  `tools/phone.sh test` therefore runs `installDebug installDebugAndroidTest`, grants the op, then runs `adb shell am instrument -w app.notesmcp.android.test/androidx.test.runner.AndroidJUnitRunner`. The output goes to `build/device-tests/instrument.txt`. On a non-MIUI device `./gradlew connectedDebugAndroidTest` works normally.
- The dialog is a secure window, so it does not appear in `screencap` output. `adb shell dumpsys window | grep mCurrentFocus` shows it.
- `adb exec-out screencap -p` works without any extra toggle. `phone.sh shot` checks the PNG signature, so an adb error is never saved as an image.
- Git Bash rewrites `/...` arguments that it passes to Windows programs. `phone.sh` sets `MSYS_NO_PATHCONV=1` and passes `D:/...` paths to adb.

## Disk

Keep the heavy files on a drive with plenty of free space: the project, the Gradle caches (`GRADLE_USER_HOME`) and the Gradle zip.
Don't let Gradle fall back to `~/.gradle`; always load `tools/env.*`. Check free space with `df -h`.

## Network quirk (Gradle wrapper)

`services.gradle.org` redirects distribution downloads to `release-assets.githubusercontent.com`. From this network that host's first IPv4 address (185.199.109.133) doesn't accept connections. curl falls back after about 21 s, but Java's `HttpURLConnection` does not, so the wrapper's download and its URL check time out.
The 8.11.1 zip was downloaded with curl, its SHA-256 was checked against the published `.sha256`, and it was placed in `D:/dev/gradle-home/wrapper/dists/gradle-8.11.1-bin/<hash>/`. The wrapper enforces `distributionSha256Sum`.
On a new machine where the download hangs, repeat that: run `./gradlew --version` once to create the directory, copy the zip in, and run it again. Maven dependencies (dl.google.com, repo.maven.apache.org) are not affected.
