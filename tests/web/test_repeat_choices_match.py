"""The repeat choices offered by the web and the phone are the same, in the server's words."""

from __future__ import annotations

import json
import re
from pathlib import Path

from notesmcp.core.recurrence import parse_rule

ROOT = Path(__file__).resolve().parents[2]
CAPTURE = ROOT / "src" / "notesmcp" / "web" / "static" / "capture.js"
ANDROID = ROOT / "android" / "app" / "src" / "main"
KOTLIN = ANDROID / "kotlin" / "app" / "notesmcp" / "android"
CHOICES = KOTLIN / "ui" / "feature" / "item" / "RepeatChoice.kt"
STRINGS = ANDROID / "res" / "values" / "strings.xml"


def _web() -> list[tuple[str, str]]:
    found = re.search(r"NM\.REPEATS = (\[.*?\]\]);", CAPTURE.read_text(encoding="utf-8"))
    assert found, "NM.REPEATS not found in capture.js"
    return [(key, label) for key, label in json.loads(found.group(1))]


def _android() -> list[tuple[str, str]]:
    strings = dict(
        re.findall(r'<string name="(\w+)">([^<]*)</string>', STRINGS.read_text(encoding="utf-8"))
    )
    pairs = re.findall(r'\w+\("([\w:]+)", R\.string\.(\w+)\)', CHOICES.read_text(encoding="utf-8"))
    return [(rule, strings[name]) for rule, name in pairs]


def test_each_web_choice_is_a_rule_the_server_stores_and_names_the_same() -> None:
    for key, label in _web():
        rule = parse_rule(key)
        assert (rule.key(), rule.label()) == (key, label)


def test_the_phone_offers_the_web_choices_in_the_same_order_and_words() -> None:
    web = [(key, f"Repeat {label[0].lower()}{label[1:]}") for key, label in _web()]
    assert _android() == web
