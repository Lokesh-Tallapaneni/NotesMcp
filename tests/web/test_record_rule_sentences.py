"""Every rule a record write or a type definition can break reads as a sentence on the web."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "notesmcp"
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


def _rules_said() -> set[str]:
    script = (SRC / "web" / "static" / "records.js").read_text(encoding="utf-8")
    body = script[script.index("function say(e)") : script.index("function errorsOf")]
    return set(re.findall(r"^\s*([a-z_]+):", body, re.M))


def test_the_scan_finds_the_rules() -> None:
    assert {"reserved_name", "fields_required", "invalid_name", "required"} <= _rules_raised()


def test_every_rule_has_a_sentence_on_the_records_pages() -> None:
    missing = _rules_raised() - _rules_said()
    assert not missing, f"records.js say() shows these as bare codes: {sorted(missing)}"
