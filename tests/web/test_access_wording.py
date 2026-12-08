"""The first-run Setup page and Settings, Access, describe the sign-in choice in the same words.

Programs on this computer keep using the API and MCP without a key whichever is chosen (owner
ruling D-B15), so neither page may promise a lock that only covers the pages.
"""

from __future__ import annotations

from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web"
SIGNED_IN = "Only people who are signed in"
WHAT_IT_DOES = (
    "Every page asks for your password, also on this computer. Programs on this computer can "
    "still use the API and MCP without a key; other computers always need a key."
)


def test_setup_and_settings_word_the_signed_in_choice_alike() -> None:
    setup = (WEB / "templates" / "settings" / "setup.html").read_text(encoding="utf-8")
    settings = (WEB / "static" / "settings.js").read_text(encoding="utf-8")
    for page in (setup, settings):
        assert SIGNED_IN in page and WHAT_IT_DOES in page
    assert "Only me" not in setup
