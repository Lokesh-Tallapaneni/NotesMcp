#!/usr/bin/env bash
# Build / install / launch / screenshot loop against a USB-connected phone.
# Usage: tools/phone.sh <devices|install|run [name]|shot <name>|uninstall|logcat [lines]|reverse|test>
# Set ANDROID_SERIAL to pick a device when more than one is attached. Parallel agents: see tools/worktree.sh.
set -euo pipefail

# Windows-form path (D:/...) when available: adb.exe gets it verbatim because path conversion is off below.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && { pwd -W 2>/dev/null || pwd; })"
# shellcheck source=tools/env.sh
source "$ROOT/tools/env.sh"
export MSYS_NO_PATHCONV=1   # stop Git Bash rewriting adb arguments that look like paths

# A worktree at D:/dev/wt/android-<name> builds a debug app with id suffix ".<name>" so parallel agents
# never overwrite each other's install; the main checkout has no suffix. APP_ID_SUFFIX overrides.
if [ -z "${APP_ID_SUFFIX+x}" ]; then
  case "$ROOT" in
    */wt/android-*) APP_ID_SUFFIX=".${ROOT##*/android-}" ;;
    *) APP_ID_SUFFIX="" ;;
  esac
fi
PKG="app.notesmcp.android$APP_ID_SUFFIX"
ACTIVITY="$PKG/${PHONE_ACTIVITY:-app.notesmcp.android.MainActivity}"   # PHONE_ACTIVITY=.gallery.GalleryActivity for the debug gallery
APK="$ROOT/app/build/outputs/apk/debug/app-debug.apk"
TEST_APK="$ROOT/app/build/outputs/apk/androidTest/debug/app-debug-androidTest.apk"
# PHONE_PREBUILT=1: install the APKs built on the build server (a local remote-build script) and build nothing here.
if [ "${PHONE_PREBUILT:-}" = "1" ]; then
  APK="$ROOT/build/remote/apk/debug/app-debug.apk"
  TEST_APK="$ROOT/build/remote/apk/androidTest/debug/app-debug-androidTest.apk"
fi
build_apks() { [ "${PHONE_PREBUILT:-}" = "1" ] || gradlew "$@"; }
SHOTS="$ROOT/build/screenshots"
PORT=8765

die() { echo "phone.sh: error: $*" >&2; exit 1; }

# The phone is one shared resource: take a lock (a directory, atomic on every OS) before anything that
# installs, launches, taps or screenshots. Waits up to 20 min; a lock older than 30 min is treated as abandoned.
LOCK_DIR="D:/dev/phone.lock"
LOCK_HELD=0
acquire_phone() {
  local waited=0
  while ! mkdir "$LOCK_DIR" 2>/dev/null; do
    local age
    age=$(( $(date +%s) - $(stat -c %Y "$LOCK_DIR" 2>/dev/null || date +%s) ))
    if [ "$age" -gt 1800 ]; then
      echo "phone.sh: removing abandoned phone lock held by: $(cat "$LOCK_DIR/owner" 2>/dev/null || echo unknown)" >&2
      rm -rf "$LOCK_DIR"; continue
    fi
    [ "$waited" -lt 1200 ] || die "phone lock held by $(cat "$LOCK_DIR/owner" 2>/dev/null || echo unknown) for over 20 min"
    [ $((waited % 30)) -ne 0 ] || echo "phone.sh: waiting for the phone (held by $(cat "$LOCK_DIR/owner" 2>/dev/null || echo unknown))..." >&2
    sleep 5; waited=$((waited + 5))
  done
  echo "$ROOT pid=$$ since $(date +%H:%M:%S)" > "$LOCK_DIR/owner"
  LOCK_HELD=1
  trap release_phone EXIT
}
release_phone() { [ "$LOCK_HELD" -eq 1 ] && rm -rf "$LOCK_DIR" && LOCK_HELD=0 || true; }
gradlew() { (cd "$ROOT" && ./gradlew "-PappIdSuffix=$APP_ID_SUFFIX" "$@"); }

require_device() {
  command -v adb >/dev/null 2>&1 || die "adb not found (expected under $ANDROID_HOME/platform-tools)"
  local states
  states="$(adb devices | tail -n +2 | grep -v '^\s*$' || true)"
  [ -n "$states" ] || die "no device attached. Plug in the phone and enable USB debugging."
  if [ -n "${ANDROID_SERIAL:-}" ]; then
    echo "$states" | grep -q "^${ANDROID_SERIAL}[[:space:]]\+device$" \
      || die "device $ANDROID_SERIAL not ready. adb devices says:"$'\n'"$states"
    return
  fi
  local ready
  ready="$(echo "$states" | grep -c '[[:space:]]device$' || true)"
  if [ "$ready" -eq 0 ]; then
    die "device not ready (unauthorized/offline?). Accept the USB debugging prompt on the phone. adb devices says:"$'\n'"$states"
  elif [ "$ready" -gt 1 ]; then
    die "more than one device attached; export ANDROID_SERIAL=<serial>."$'\n'"$states"
  fi
}

cmd_devices() { adb devices -l; }

# Wake and unlock if the keyguard is up, using scripts/unlock.sh (gitignored, never committed) or PHONE_UNLOCK_SCRIPT.
ensure_unlocked() {
  adb shell "input keyevent KEYCODE_WAKEUP" >/dev/null 2>&1 || true
  sleep 1
  adb shell "dumpsys window | grep -m1 isKeyguardShowing" | grep -q true || return 0
  if [ -z "${PHONE_UNLOCK_SCRIPT:-}" ]; then   # default: scripts/unlock.sh (gitignored) in this checkout or the main one
    local common; common="$(cd "$ROOT" && git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
    for c in "$ROOT/scripts/unlock.sh" "${common%/.git}/scripts/unlock.sh"; do
      if [ -f "$c" ]; then PHONE_UNLOCK_SCRIPT="$c"; break; fi
    done
  fi
  [ -n "${PHONE_UNLOCK_SCRIPT:-}" ] && [ -f "$PHONE_UNLOCK_SCRIPT" ]     || die "the phone is locked. Unlock it, or create scripts/unlock.sh (gitignored) or set PHONE_UNLOCK_SCRIPT."
  bash "$PHONE_UNLOCK_SCRIPT"
  adb shell "dumpsys window | grep -m1 isKeyguardShowing" | grep -q true && die "the phone is still locked after PHONE_UNLOCK_SCRIPT ran"
  return 0
}

# Run an adb command that triggers an on-phone confirmation (install) while approve-dialogs.sh taps it.
with_dialogs() {
  local rc=0
  "$@" & local pid=$!
  "$ROOT/tools/approve-dialogs.sh" "$pid" & local watcher=$!
  wait "$pid" || rc=$?
  kill "$watcher" 2>/dev/null || true; wait "$watcher" 2>/dev/null || true
  return "$rc"
}

cmd_install() {
  require_device
  ensure_unlocked
  build_apks assembleDebug
  [ -f "$APK" ] || die "APK not found after build: $APK"
  local out
  if ! out="$(with_dialogs adb install -r -d "$APK" 2>&1)"; then
    echo "$out" >&2
    case "$out" in
      *INSTALL_FAILED_USER_RESTRICTED*)
        die "install blocked by the phone. On Xiaomi/HyperOS enable Settings > Additional settings > Developer options > 'Install via USB' (needs a Mi account + SIM), then retry. If a confirmation dialog appeared on the phone, it was declined or timed out." ;;
      *INSTALL_FAILED_UPDATE_INCOMPATIBLE*)
        die "an APK with a different signature is installed. Run: tools/phone.sh uninstall" ;;
      *) die "adb install failed (see output above)" ;;
    esac
  fi
  echo "$out"
}

cmd_shot() {
  local name="${1:-}"
  [ -n "$name" ] || die "usage: phone.sh shot <name>"
  require_device
  mkdir -p "$SHOTS"
  local file="$SHOTS/$name.png"
  adb exec-out screencap -p > "$file" || die "screencap failed"
  # Verify the PNG signature so a silent adb error is not saved as a "screenshot".
  [ "$(head -c 4 "$file" | od -An -c | tr -d ' ')" = "211PNG" ] || die "screencap did not return a PNG (got: $(head -c 120 "$file"))"
  echo "saved $file"
}

cmd_run() {
  local name="${1:-run}"
  cmd_install
  adb shell am force-stop "$PKG"
  adb shell am start -W -n "$ACTIVITY" || die "could not start $ACTIVITY"
  sleep 2
  cmd_shot "$name"
}

cmd_uninstall() {
  require_device
  adb uninstall "$PKG" || die "uninstall failed (is $PKG installed?)"
}

cmd_logcat() {
  local lines="${1:-200}"
  require_device
  local pid
  pid="$(adb shell pidof "$PKG" | tr -d '\r' || true)"
  [ -n "$pid" ] || die "$PKG is not running; start it with: tools/phone.sh run"
  adb logcat -d --pid="$pid" -t "$lines"
}

cmd_reverse() {
  require_device
  adb reverse "tcp:$PORT" "tcp:$PORT" || die "adb reverse failed"
  adb reverse --list
  echo "phone's http://localhost:$PORT now reaches this laptop's port $PORT (until the cable is unplugged / adb restarts)"
}

# MIUI/HyperOS op 10021 ("Open new windows while running in the background") defaults to ignore,
# which aborts the activity launch ActivityScenario makes from the instrumentation process
# (system log: START ... result code=102) and hangs the test. Grant it for our package only.
allow_background_start() {
  local mode
  mode="$(adb shell cmd appops get "$PKG" 10021 2>/dev/null || true)"   # no pipe into grep -q: SIGPIPE + pipefail
  case "$mode" in *'MIUIOP(10021)'*) ;; *) return 0 ;; esac
  adb shell cmd appops set "$PKG" 10021 allow || die "could not grant MIUIOP(10021) to $PKG"
  echo "granted MIUIOP(10021) (background activity start) to $PKG"
}

# Not `gradlew connectedDebugAndroidTest`: on HyperOS every (re)install resets MIUIOP(10021) to ignore and that
# task installs then instruments with no gap to re-grant it, so the test hangs. Install, grant, then instrument.
cmd_test() {
  require_device
  ensure_unlocked
  build_apks assembleDebug assembleDebugAndroidTest
  with_dialogs adb install -r -d "$APK" >/dev/null || die "could not install the app"
  with_dialogs adb install -r -d "$TEST_APK" >/dev/null || die "could not install the test APK"
  allow_background_start
  mkdir -p "$ROOT/build/device-tests"
  local report="$ROOT/build/device-tests/instrument.txt" out
  out="$(adb shell am instrument -w "$PKG.test/androidx.test.runner.AndroidJUnitRunner" 2>&1 | tr -d '\r')" || true
  printf '%s\n' "$out" | tee "$report"
  case "$out" in
    *FAILURES!!!*|*"Process crashed"*|*INSTRUMENTATION_FAILED*) die "instrumented tests failed (full output: $report)" ;;
    *"OK ("*) echo "instrumented tests passed (output: $report)" ;;
    *) die "could not read a test result from am instrument (full output: $report)" ;;
  esac
}

usage() {
  sed -n '2,4p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

sub="${1:-}"
[ $# -gt 0 ] && shift
case "$sub" in install|run|shot|uninstall|test) acquire_phone ;; esac
case "$sub" in
  devices)   cmd_devices "$@" ;;
  install)   cmd_install "$@" ;;
  run)       cmd_run "$@" ;;
  shot)      cmd_shot "$@" ;;
  uninstall) cmd_uninstall "$@" ;;
  logcat)    cmd_logcat "$@" ;;
  reverse)   cmd_reverse "$@" ;;
  test)      cmd_test "$@" ;;
  ""|-h|--help|help) usage ;;
  *) usage >&2; die "unknown subcommand: $sub" ;;
esac
