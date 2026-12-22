"""Android's help text sends people to places in Settings that the web really has (UX-506)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STRINGS = ROOT / "android" / "app" / "src" / "main" / "res" / "values" / "strings.xml"
WEB = ROOT / "src" / "notesmcp" / "web"
SEP = " \u203a "  # the one separator for a path in Settings, on both surfaces


def _tabs() -> list[str]:
    page = (WEB / "templates" / "settingspage.html").read_text(encoding="utf-8")
    return re.findall(r'data-tab="[a-z-]+"[^>]*>([^<]+)<', page)


def _after_settings() -> list[str]:
    text = STRINGS.read_text(encoding="utf-8")
    return [m.group(1) for m in re.finditer("Settings" + SEP + r"([^<.,;]+)", text)]


def test_every_settings_place_android_names_is_a_web_tab() -> None:
    tails = _after_settings()
    assert tails, "no Settings places found in strings.xml"
    tabs = _tabs()
    unknown = [t for t in tails if not any(t.startswith(tab) for tab in tabs)]
    assert unknown == [], unknown


def test_the_one_section_android_names_is_the_phone_section_of_the_mcp_server_tab() -> None:
    sections = {t.split(" on ")[0] for t in _after_settings() if SEP in t}
    assert sections == {"MCP server" + SEP + "Connect a phone"}, sections
    settings_js = (WEB / "static" / "settings.js").read_text(encoding="utf-8")
    assert 'id="h-phone">Connect a phone</h2>' in settings_js


def test_android_writes_a_settings_place_one_way() -> None:
    text = STRINGS.read_text(encoding="utf-8")
    assert not re.search(r"Settings(,| \u2192| ->| >) ", text)
