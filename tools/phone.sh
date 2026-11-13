#!/usr/bin/env bash
# Build / install / launch / screenshot loop against a USB-connected phone.
# Usage: tools/phone.sh <devices|install|run [name]|shot <name>|uninstall|logcat [lines]|reverse|test>
# Set ANDROID_SERIAL to pick a device when more than one is attached.
set -euo pipefail

# Windows-form path (D:/...) when available: adb.exe gets it verbatim because path conversion is off below.
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && { pwd -W 2>/dev/null || pwd; })"
# shellcheck source=tools/env.sh
source "$ROOT/tools/env.sh"
export MSYS_NO_PATHCONV=1   # stop Git Bash rewriting adb arguments that look like paths

PKG="app.notesmcp.android"
ACTIVITY="$PKG/.MainActivity"
APK="$ROOT/app/build/outputs/apk/debug/app-debug.apk"
SHOTS="$ROOT/build/screenshots"
PORT=8765

die() { echo "phone.sh: error: $*" >&2; exit 1; }
gradlew() { (cd "$ROOT" && ./gradlew "$@"); }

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

cmd_install() {
  require_device
  gradlew assembleDebug
  [ -f "$APK" ] || die "APK not found after build: $APK"
  local out
  if ! out="$(adb install -r "$APK" 2>&1)"; then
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

cmd_test() {
  require_device
  gradlew connectedDebugAndroidTest
}

usage() {
  sed -n '2,4p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

sub="${1:-}"
[ $# -gt 0 ] && shift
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
