"""Shared words read the same on the web and the phone: badge counts and project health."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from tests.web.test_ds_helpers import run_ds

STRINGS = Path(__file__).parents[2] / "android/app/src/main/res/values/strings.xml"
# Web count key -> Android plurals name.
BADGES = {"today": "nav_count_today", "unsorted": "nav_count_inbox", "review": "nav_count_review"}


def _android(name: str, quantity: str, n: int) -> str:
    plurals = ET.parse(STRINGS).getroot().find(f"plurals[@name='{name}']")
    assert plurals is not None, name
    item = plurals.find(f"item[@quantity='{quantity}']")
    assert item is not None and item.text is not None, (name, quantity)
    return item.text.replace("%1$d", str(n))


@pytest.mark.parametrize(("key", "name"), BADGES.items())
def test_a_badge_count_has_the_same_words_on_both_surfaces(key: str, name: str) -> None:
    web = run_ds(f'[NM.countLabel("{key}", 1), NM.countLabel("{key}", 4)]')
    assert web == [_android(name, "one", 1), _android(name, "other", 4)]


@pytest.mark.parametrize("health", ["on_track", "at_risk", "off_track"])
def test_a_project_health_has_the_same_words_on_both_surfaces(health: str) -> None:
    android = ET.parse(STRINGS).getroot().find(f"string[@name='project_health_{health}']")
    assert android is not None and android.text == run_ds(f'NM.HEALTH["{health}"][0]')
