"""Every rule a record write or a type definition can break reads as a sentence on the web.

The phone's record form says the rules it can meet in the same words (RecordSentences.kt).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "notesmcp"
ANDROID_SENTENCES = (
    ROOT / "android/app/src/main/kotlin/app/notesmcp/android/domain/format/RecordSentences.kt"
)
RULE_SOURCES = (
    "core/records.py",
    "core/record_model.py",
    "core/record_values.py",
    "services/record_types.py",
    "services/records.py",
    "services/record_reads.py",
)


def _rules_raised() -> set[str]:
    found: set[str] = set()
    for path in RULE_SOURCES:
        text = (SRC / path).read_text(encoding="utf-8")
        found |= set(re.findall(r'(?:_error|RecordError)\(\s*[^,()]+,\s*"([a-z_]+)"', text))
        found |= set(re.findall(r'RuleError\(\s*"([a-z_]+)"', text))
    return found


def _say_body() -> str:
    script = (SRC / "web" / "static" / "records.js").read_text(encoding="utf-8")
    return script[script.index("function say(e)") : script.index("function errorsOf")]


def _rules_said() -> set[str]:
    return set(re.findall(r"^\s*([a-z_]+):", _say_body(), re.M))


def _words(fragments: list[str]) -> set[str]:
    # The fixed text around the field name and values; articles and punctuation vary by code.
    return {f for f in fragments if len(f.strip(" .,:()")) > 3 and f != "a value"}


def _web_words() -> dict[str, set[str]]:
    lines = re.findall(r"^\s*([a-z_]+):(.*)$", _say_body(), re.M)
    return {rule: _words(re.findall(r'"([^"]*)"', expr)) for rule, expr in lines}


def _android_words() -> dict[str, set[str]]:
    text = ANDROID_SENTENCES.read_text(encoding="utf-8")
    pairs = re.findall(r'^\s*"([a-z_]+)" to \{[^>]*-> "(.*)" \}', text, re.M)
    # Words passed to a helper inside ${...} (a plural noun) count as fixed text too.
    return {
        rule: _words(re.split(r"\$\{[^}]*\}|\$who", t) + re.findall(r'\$\{[^}]*?"([^"]+)"', t))
        for rule, t in pairs
    }


def test_the_scan_finds_the_rules() -> None:
    assert {"reserved_name", "fields_required", "invalid_name", "required"} <= _rules_raised()


def test_every_rule_has_a_sentence_on_the_records_pages() -> None:
    missing = _rules_raised() - _rules_said()
    assert not missing, f"records.js say() shows these as bare codes: {sorted(missing)}"


def test_the_phone_says_each_rule_in_the_web_words() -> None:
    android, web = _android_words(), _web_words()
    assert {"required", "type", "too_large"} <= android.keys()
    differ = {r: (w, web.get(r)) for r, w in android.items() if w != web.get(r)}
    assert not differ, f"RecordSentences.kt and records.js say() differ: {differ}"


def _say_in_node(error: dict[str, object]) -> str:
    script = (SRC / "web" / "static" / "records.js").read_text(encoding="utf-8")
    shared = (SRC / "web" / "static" / "ds.js").read_text(encoding="utf-8")
    helpers = re.findall(r"^\s*(function plural\(.*)$", script, re.M)
    human = re.search(r"^\s*NM\.humanName = (function .*);$", shared, re.M)
    assert human, "ds.js no longer defines NM.humanName on one line"
    program = "\n".join(
        [
            *helpers,
            f"var human = {human.group(1)};",
            _say_body(),
            f"process.stdout.write(say({json.dumps(error)}));",
        ]
    )
    done = subprocess.run(
        ["node", "-e", program], capture_output=True, text=True, timeout=30, check=True
    )
    return done.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
@pytest.mark.parametrize(
    ("rule", "limit", "sentence"),
    [
        ("min_length", 1, "Name needs at least 1 character."),
        ("min_length", 3, "Name needs at least 3 characters."),
        ("max_length", 1, "Name can have at most 1 character."),
        ("min_items", 1, "Name needs at least 1 item."),
        ("max_items", 5, "Name can have at most 5 items."),
    ],
)
def test_a_limit_of_one_reads_in_the_singular(rule: str, limit: int, sentence: str) -> None:
    assert _say_in_node({"path": "name", "rule": rule, "expected": limit}) == sentence
