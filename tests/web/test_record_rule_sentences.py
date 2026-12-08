"""Every rule a record write or a type definition can break reads as a sentence on the web.

The phone's record form says the rules it can meet in the same words (RecordSentences.kt).
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "notesmcp"
ANDROID_SENTENCES = (
    ROOT / "android/app/src/main/kotlin/app/notesmcp/android/domain/format/RecordSentences.kt"
)
RULE_SOURCES = (
    "core/records.py",
    "core/record_model.py",
    "services/record_types.py",
    "services/records.py",
    "services/record_reads.py",
)


def _rules_raised() -> set[str]:
    found: set[str] = set()
    for path in RULE_SOURCES:
        text = (SRC / path).read_text(encoding="utf-8")
        found |= set(re.findall(r'(?:_error|RecordError)\(\s*[^,()]+,\s*"([a-z_]+)"', text))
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
    return {rule: _words(re.split(r"\$\{[^}]*\}|\$who", t)) for rule, t in pairs}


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
