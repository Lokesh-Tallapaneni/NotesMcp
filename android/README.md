# NotesMCP for Android

The phone app for a NotesMCP server. It shows the same Today, Inbox, Tasks, Notes, projects, records and agent chats as the web app, and keeps a copy on the phone, so you can read and change things offline. Changes are sent when the phone is back online.

To install the app and connect it to your server, follow [The phone app](../documentation/getting-started/phone.md). This page is for people who work on the app.

## What you need

| Piece | Version |
|---|---|
| JDK | 17 (the one bundled with Android Studio works; newer ones may be too new for this Gradle plugin) |
| Android SDK | compile and target SDK 35; the app runs on Android 8.0 (SDK 26) or newer |
| Gradle | 8.11.1, downloaded by `./gradlew` |

The app is written in Kotlin with Jetpack Compose (its own design system, no Material3) and Room. Every version is in [gradle/libs.versions.toml](gradle/libs.versions.toml).

## Build and test

Set `JAVA_HOME` to JDK 17 and `ANDROID_HOME` to your Android SDK, then run in this folder:

```bash
./gradlew assembleDebug                              # the APK, in app/build/outputs/apk/debug/
./gradlew ktlintCheck detekt testDebugUnitTest       # style, static checks, unit and architecture tests
./gradlew connectedDebugAndroidTest                  # tests on a connected phone or emulator
```

On Windows, use `.\gradlew.bat` in PowerShell.

`./gradlew assembleRelease` makes a minified APK. It is unsigned, so you need your own key to install it.

### The scripts in `tools/`

`tools/phone.sh` builds, installs, starts and screenshots the app on a phone connected by USB; run it without arguments to see its commands. The scripts were written for Git Bash on Windows, and some of their default paths are on a `D:` drive. `tools/env.sh` and `tools/env.ps1` use your own locations if you set `NOTESMCP_JAVA_HOME`, `ANDROID_HOME` and `GRADLE_USER_HOME` first.

## Use a server on your computer

Start the server (`uv run notesmcp --web`), connect the phone by USB and run:

```bash
adb reverse tcp:8765 tcp:8765
```

The phone then reaches it at `http://localhost:8765`. Run the command again after you unplug the cable. Develop against throwaway data, as [Develop NotesMCP](../documentation/develop/index.md) shows.

## How the code is laid out

One Gradle module, `:app`, with its code in `app/src/main/kotlin/app/notesmcp/android/`:

| Folder | What it holds |
|---|---|
| `ui` | Screens and the design system |
| `data` | Repositories, the server API, the local database, sync and the queue of unsent changes |
| `domain` | The app's models and rules, in plain Kotlin |
| `core` | Small shared parts that depend on nothing else |
| `di` | Where everything is wired together |

Screens read only the local database, never the network. A test checks that each layer uses only the layers it may.

`fixtures/` holds recorded server answers. Tests on both sides read them, so an API change that would break the app fails a test. Change the server and the app together.

## Before you send a change

Read [CONTRIBUTING.md](../CONTRIBUTING.md), then [CLAUDE.md](CLAUDE.md), which holds the app's engineering rules. Background is in the [spec](docs/spec.md) and the [decisions log](docs/DECISIONS.md).

## Problems you may meet

### Xiaomi phones (HyperOS)

- Every install over USB asks on the phone. Tap **Install** within about 15 seconds, or it fails with `INSTALL_FAILED_USER_RESTRICTED`.
- `connectedDebugAndroidTest` hangs, because each install turns off the permission to open windows from the background. Use `tools/phone.sh test`, which turns it back on before the tests start.

### Network quirk (Gradle wrapper)

If the Gradle download hangs, download `gradle-8.11.1-bin.zip` yourself. Run `./gradlew --version` once so it creates its folder under `wrapper/dists/` in your Gradle home, copy the zip there and run it again. The wrapper checks the file's SHA-256.
