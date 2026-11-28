"""The documents say what the server's time zone is when NOTESMCP_TIMEZONE is not set."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCS = [".env.example", "README.md", "CLAUDE.md", "CHANGELOG.md"]
STALE = re.compile(r"default `?UTC`?\b(?! when)", re.IGNORECASE)


@pytest.mark.parametrize("name", DOCS)
def test_no_document_says_the_time_zone_defaults_to_utc(name: str) -> None:
    text = (ROOT / name).read_text(encoding="utf-8")
    stale = [line.strip()[:120] for line in text.splitlines() if STALE.search(line)]
    assert stale == [], f"{name} still says the default is UTC: {stale}"


def test_the_changelog_records_the_change_of_default() -> None:
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "follows this computer's time zone when `NOTESMCP_TIMEZONE` is not set" in text
