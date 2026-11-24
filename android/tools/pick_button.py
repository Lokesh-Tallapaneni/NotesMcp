"""Reads a uiautomator XML dump on stdin and prints "x y" of the button to tap, or nothing.

Only confirmation buttons are ever chosen, in priority order. "Remember my choice" style checkboxes are never
touched, and neither are buttons like Deny, Cancel or Uninstall.
"""
import re
import sys
import xml.etree.ElementTree as ET

# Highest priority first. "install anyway" is Google Play Protect's override for unsigned/older builds;
# "don't send" declines uploading the APK for scanning (a privacy-preserving answer, not a risky one).
PREFERRED = ("install anyway", "install", "update", "allow", "ok", "don't send", "dont send")
BUTTON_CLASSES = ("Button", "TextView", "View", "LinearLayout", "FrameLayout")


def pick(xml_text):
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    found = {}
    for node in root.iter("node"):
        label = (node.get("text") or node.get("content-desc") or "").strip().lower()
        label = re.sub(r"\s*\(\d+\)$", "", label)  # "Deny (8)" style countdown suffixes
        if label not in PREFERRED or node.get("class", "").split(".")[-1] not in BUTTON_CLASSES:
            continue
        if node.get("clickable") != "true" and not node.get("class", "").endswith("Button"):
            continue
        bounds = list(map(int, re.findall(r"\d+", node.get("bounds", ""))))
        if len(bounds) == 4:
            found.setdefault(label, ((bounds[0] + bounds[2]) // 2, (bounds[1] + bounds[3]) // 2))
    for label in PREFERRED:
        if label in found:
            return found[label]
    return None


if __name__ == "__main__":
    spot = pick(sys.stdin.read())
    if spot:
        print(*spot)
