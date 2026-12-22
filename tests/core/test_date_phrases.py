"""One table of capture phrases: the server, the web capture box and Android read each the same way.

The table is ``android/fixtures/capture_phrases.json``; Android's ``CapturePhrasesTest`` reads the
same file, so a phrase that one surface reads differently fails on that surface.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import CAPTURE_DATE_PHRASE, parse_when

ROOT = Path(__file__).resolve().parents[2]
TABLE: dict[str, Any] = json.loads(
    (ROOT / "android" / "fixtures" / "capture_phrases.json").read_text(encoding="utf-8")
)
TODAY = date.fromisoformat(TABLE["today"])
DAY = LocalDay(clock=lambda: datetime(TODAY.year, TODAY.month, TODAY.day, 10, tzinfo=UTC))
CASES: list[dict[str, Any]] = TABLE["captures"]
DATED = [c for c in CASES if c["phrase"] is not None]


@pytest.mark.parametrize("case", DATED, ids=[c["text"] for c in DATED])
def test_the_server_reads_each_phrase_to_the_same_day(case: dict[str, Any]) -> None:
    assert CAPTURE_DATE_PHRASE.fullmatch(case["phrase"])
    when = parse_when(case["phrase"], day=DAY)
    assert when is not None and DAY.date_of(when) == date.fromisoformat(case["date"])


UNDATED = [c for c in CASES if c["phrase"] is None]


@pytest.mark.parametrize("case", UNDATED, ids=[c["text"] for c in UNDATED])
def test_a_line_without_a_phrase_has_no_words_the_server_would_lift(case: dict[str, Any]) -> None:
    words = case["text"].split()
    spans = [" ".join(words[i:j]) for i in range(len(words)) for j in range(i + 1, len(words) + 1)]
    assert not [s for s in spans if CAPTURE_DATE_PHRASE.fullmatch(s)]


def test_a_day_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ValueError):
        parse_when("feb 30", day=DAY)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_web_capture_reads_the_same_title_phrase_and_priority() -> None:
    expr = "[" + ",".join(f"NM.parseCapture({json.dumps(c['text'])})" for c in CASES) + "]"
    done = subprocess.run(
        ["node", str(ROOT / "tests" / "web" / "ds_harness.js")],
        env={
            **os.environ,
            "DS_PATH": str(ROOT / "src" / "notesmcp" / "web" / "static" / "ds.js"),
            "DS_EXTRA": str(ROOT / "src" / "notesmcp" / "web" / "static" / "capture.js"),
            "DS_EXPR": expr,
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    got = [(g["title"], g["dateWord"], g["priority"]) for g in json.loads(done.stdout)]
    assert got == [(c["title"], c["phrase"], c["priority"]) for c in CASES]
