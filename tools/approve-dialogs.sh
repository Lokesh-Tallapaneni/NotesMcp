#!/usr/bin/env bash
# Taps the on-phone confirmation dialogs that block unattended installs (Xiaomi "Install via USB" and similar).
# Usage: tools/approve-dialogs.sh <watched-pid>   - runs until that process exits (phone.sh starts it around adb install).
# It matches buttons by their visible label, never by fixed coordinates, and never ticks "Remember my choice".
# Only these dialogs are touched: the Xiaomi install prompt (AdbInstallActivity) and the package installer.
set -uo pipefail
export MSYS_NO_PATHCONV=1
ADB="${ANDROID_HOME:-$LOCALAPPDATA/Android/Sdk}/platform-tools/adb.exe"
S="${ANDROID_SERIAL:-}"; [ -n "$S" ] && ADB_S=(-s "$S") || ADB_S=()
WATCH="${1:?usage: approve-dialogs.sh <pid>}"
adb() { "$ADB" "${ADB_S[@]}" "$@"; }

while kill -0 "$WATCH" 2>/dev/null; do
  focus="$(adb shell "dumpsys window | grep -m1 mCurrentFocus" 2>/dev/null | tr -d '\r')"
  case "$focus" in
    *AdbInstallActivity*|*com.android.packageinstaller*|*com.google.android.packageinstaller*)
      adb shell "uiautomator dump /data/local/tmp/_dlg.xml >/dev/null 2>&1; cat /data/local/tmp/_dlg.xml; rm -f /data/local/tmp/_dlg.xml" 2>/dev/null \
        | python -c '
import re, sys, xml.etree.ElementTree as ET
try: root = ET.fromstring(sys.stdin.read())
except Exception: sys.exit(1)
for n in root.iter("node"):
    t = (n.get("text") or "").strip().lower()
    if n.get("class","").endswith("Button") and t in ("install", "update", "allow", "ok"):
        b = list(map(int, re.findall(r"\d+", n.get("bounds",""))))
        print((b[0]+b[2])//2, (b[1]+b[3])//2); break
' > /tmp/_dlg_xy 2>/dev/null
      if [ -s /tmp/_dlg_xy ]; then read -r x y < /tmp/_dlg_xy; adb shell "input tap $x $y"; echo "approve-dialogs: tapped at $x,$y" >&2; sleep 2; fi ;;
  esac
  sleep 0.5
done
