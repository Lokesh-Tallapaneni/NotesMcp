"""C8 (design C08): one name per concept; shared error sentences read the same everywhere."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORDING = ROOT / "claudedocs" / "wording"
WEB = ROOT / "src" / "notesmcp" / "web"
TERMS = json.loads((WORDING / "terms.json").read_text(encoding="utf-8"))
ERRORS = json.loads((WORDING / "errors.json").read_text(encoding="utf-8"))


def _readable_files() -> list[Path]:
    files = [p for p in (WEB / "static").glob("*.js") if p.name != "htmx.min.js"]
    files += list((WEB / "templates").rglob("*.html"))
    files += [ROOT / "README.md"]
    return sorted(files)


@pytest.mark.parametrize("path", _readable_files(), ids=lambda p: p.name)
def test_no_banned_phrase_is_written_where_people_read(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    found = [
        phrase
        for phrase in TERMS["banned"]
        if re.search(rf"(?<![\w-]){re.escape(phrase)}(?![\w:-])", text)
        and not (phrase == "Credential store" and path.name == "README.md")
    ]
    assert found == [], f"{path.name} uses {found}; see claudedocs/glossary.md"


def test_the_banned_list_explains_itself_and_has_no_blank_entries() -> None:
    assert all(p.strip() for p in TERMS["banned"]) and len(set(TERMS["banned"])) == len(
        TERMS["banned"]
    )
    assert set(TERMS["why"]) <= set(TERMS["banned"])


def test_the_web_error_map_is_the_shared_file() -> None:
    text = (WEB / "static" / "ds.js").read_text(encoding="utf-8")
    start = text.index("NM.ERROR_TEXT = ") + len("NM.ERROR_TEXT = ")
    depth, end = 0, start
    for i, ch in enumerate(text[start:], start):
        depth += ch == "{"
        depth -= ch == "}"
        if depth == 0:
            end = i + 1
            break
    assert json.loads(text[start:end]) == ERRORS


def test_every_error_sentence_is_one_plain_sentence_with_known_placeholders() -> None:
    for key, sentence in ERRORS.items():
        assert sentence.endswith((".", "…")) or sentence[-1].isalpha() is False, key
        assert set(re.findall(r"\{(\w+)\}", sentence)) <= {"scope", "seconds"}, key
        assert "  " not in sentence and sentence == sentence.strip(), key
