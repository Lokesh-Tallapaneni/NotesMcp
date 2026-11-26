"""One table of date phrases: the server reads each the same way the capture box lifts it out.

The table is the one in claudedocs/round4-contract.md section 4 (Android implements it too).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from notesmcp.core.clock import LocalDay
from notesmcp.core.dates import CAPTURE_DATE_PHRASE, parse_when

ROOT = Path(__file__).resolve().parents[2]
DAY = LocalDay(clock=lambda: datetime(2026, 11, 26, 10, tzinfo=UTC))  # Thursday 26 Nov 2026

# (typed in a capture box, the title left, the phrase lifted out, the day it means)
TABLE = [
    ("Pay rent tomorrow", "Pay rent", "tomorrow", date(2026, 11, 27)),
    ("Call Sam fri", "Call Sam", "fri", date(2026, 11, 27)),
    ("Call Sam next fri", "Call Sam", "next fri", date(2026, 11, 27)),
    ("Standup this thursday", "Standup", "this thursday", date(2026, 12, 3)),
    ("Renew passport dec 4", "Renew passport", "dec 4", date(2026, 12, 4)),
    ("Renew passport 4 dec", "Renew passport", "4 dec", date(2026, 12, 4)),
    ("Renew passport december 4th", "Renew passport", "december 4th", date(2026, 12, 4)),
    ("Renew passport 4th of december", "Renew passport", "4th of december", date(2026, 12, 4)),
    ("Renew passport dec 4 2027", "Renew passport", "dec 4 2027", date(2027, 12, 4)),
    ("Renew passport 4 dec 2027", "Renew passport", "4 dec 2027", date(2027, 12, 4)),
    ("Trip jan 5", "Trip", "jan 5", date(2027, 1, 5)),
    ("Review nov 26", "Review", "nov 26", date(2026, 11, 26)),
    ("Follow up in 3 days", "Follow up", "in 3 days", date(2026, 11, 29)),
    ("Follow up in 2 weeks", "Follow up", "in 2 weeks", date(2026, 12, 10)),
]
NOT_DATES = ["Ship 5/1", "Plan this weekend", "Close end of month", "May the force"]


@pytest.mark.parametrize(("typed", "title", "phrase", "day"), TABLE)
def test_the_server_reads_each_phrase_to_the_same_day(
    typed: str, title: str, phrase: str, day: date
) -> None:
    assert CAPTURE_DATE_PHRASE.fullmatch(phrase)
    when = parse_when(phrase, day=DAY)
    assert when is not None and DAY.date_of(when) == day


@pytest.mark.parametrize("typed", NOT_DATES)
def test_phrases_outside_the_grammar_are_not_lifted(typed: str) -> None:
    assert not any(CAPTURE_DATE_PHRASE.fullmatch(" ".join(typed.split()[i:])) for i in range(1, 4))


def test_a_day_that_does_not_exist_is_refused() -> None:
    with pytest.raises(ValueError):
        parse_when("feb 30", day=DAY)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_the_web_capture_lifts_the_same_phrases() -> None:
    expr = (
        "["
        + ",".join(f"NM.parseCapture({json.dumps(t)})" for t, *_ in TABLE)
        + "].concat(["
        + ",".join(f"NM.parseCapture({json.dumps(t)})" for t in NOT_DATES)
        + "])"
    )
    done = subprocess.run(
        ["node", str(ROOT / "tests" / "web" / "ds_harness.js")],
        env={
            **os.environ,
            "DS_PATH": str(ROOT / "src" / "notesmcp" / "web" / "static" / "ds.js"),
            "DS_EXPR": expr,
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    for (typed, title, phrase, _), got in zip(TABLE, out, strict=False):
        assert (got["title"], got["dateWord"]) == (title, phrase), typed
    for typed, got in zip(NOT_DATES, out[len(TABLE) :], strict=True):
        assert got["dateWord"] is None, typed
