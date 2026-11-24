#!/usr/bin/env bash
# Taps the on-phone confirmation dialogs that block unattended installs (Xiaomi "Install via USB" and similar).
# Usage: tools/approve-dialogs.sh <watched-pid>   - runs until that process exits (phone.sh starts it around adb install).
# It matches buttons by their visible label, never by fixed coordinates, and never ticks "Remember my choice".
# Only these windows are touched: the Xiaomi install prompt (AdbInstallActivity), the package installer, and Google
# Play / Play Protect ("Install anyway" for unsigned or older builds). Button choice lives in pick_button.py.
set -uo pipefail
export MSYS_NO_PATHCONV=1
ADB="${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}/platform-tools/adb.exe"
S="${ANDROID_SERIAL:-}"; [ -n "$S" ] && ADB_S=(-s "$S") || ADB_S=()
WATCH="${1:?usage: approve-dialogs.sh <pid>}"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && { pwd -W 2>/dev/null || pwd; })";   # Windows-form path: python.exe cannot open /d/... with path conversion off
 XY="$(mktemp)"; trap 'rm -f "$XY"' EXIT
adb() { "$ADB" "${ADB_S[@]}" "$@"; }

while kill -0 "$WATCH" 2>/dev/null; do
  focus="$(adb shell "dumpsys window | grep -m1 mCurrentFocus" 2>/dev/null | tr -d '\r')"
  case "$focus" in
    *AdbInstallActivity*|*packageinstaller*|*com.android.vending*|*com.google.android.gms*)
      adb shell "uiautomator dump /data/local/tmp/_dlg.xml >/dev/null 2>&1; cat /data/local/tmp/_dlg.xml; rm -f /data/local/tmp/_dlg.xml" 2>/dev/null \
        | python "$HERE/pick_button.py" > "$XY" 2>>"${APPROVE_LOG:-/dev/null}"
      if [ -s "$XY" ]; then read -r x y < "$XY"; adb shell "input tap $x $y"; echo "approve-dialogs: tapped $x,$y on ${focus##*/}" >&2; sleep 2; fi ;;
  esac
  sleep 0.5
done
