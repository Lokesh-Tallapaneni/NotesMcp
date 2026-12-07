# ruff: noqa: E501
"""E3 (design E03): the reminder rules and the capture time token, run in node."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "notesmcp" / "web" / "static"
HARNESS = Path(__file__).with_name("ds_harness.js")


def run(body: str) -> Any:
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "reminders.js"),
            "DS_EXPR": "(async function () {" + body + "})()",
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_s01_the_time_token_is_read_and_removed_from_the_title() -> None:
    out = run("""
var cases = ["Call Sam !14:00", "Pay rent tomorrow !9am", "Lunch !12:30pm #food", "Gym !7:05", "Stand-up !9:30 AM"];
return cases.map(function (c) { var p = NM.parseCapture(c); return [p.title, p.timeWord, p.dateWord]; });
""")
    assert out == [
        ["Call Sam", "14:00", None],
        ["Pay rent", "9am", "tomorrow"],
        ["Lunch", "12:30pm", None],
        ["Gym", "7:05", None],
        ["Stand-up", "9:30am", None],
    ]


def test_s02_words_that_look_like_times_are_left_alone() -> None:
    out = run("""
var cases = ["Version !25:00", "Call !14", "Chapter !1 notes", "Meet !high", "Hello!9am"];
return cases.map(function (c) { var p = NM.parseCapture(c); return [p.timeWord, p.priority]; });
""")
    assert out == [[None, None], [None, None], [None, None], [None, "high"], [None, None]]


def test_s03_an_undone_time_chip_is_not_read_again() -> None:
    out = run("""
var p = NM.parseCapture("Call Sam !14:00", ["!14:00"]);
return [p.timeWord, p.title];
""")
    assert out == [None, "Call Sam !14:00"]


def test_s04_only_tasks_with_a_time_inside_the_window_are_due() -> None:
    out = run("""
var now = Date.parse("2026-11-25T10:00:00");
var at = function (h, m) { return new Date(2026, 10, 25, h, m).toISOString(); };
var items = [
  { id: "a", due_at: at(10, 5) }, { id: "b", due_at: at(10, 30) }, { id: "c", due_at: at(9, 55) },
  { id: "d", due_at: at(9, 0) }, { id: "e", due_at: at(0, 0) }, { id: "f", due_at: at(10, 5), done: true },
  { id: "g", due_at: null },
];
var seen = { ["c|" + at(9, 55)]: 1 };
var ids = function (lead) { return NM.reminders.due(items, now, lead, seen).map(function (i) { return i.id; }); };
return [ids(10), ids(30), ids(0)];
""")
    # lead 10: a (due in 5 min); lead 30 adds b; c already announced; d is over 15 min late; e is a date only
    assert out == [["a"], ["a", "b"], []]


def test_s05_a_due_time_at_midnight_means_a_day_not_a_time() -> None:
    out = run("""
return [NM.reminders.hasTime(new Date(2026, 10, 25, 0, 0).toISOString()), NM.reminders.hasTime(new Date(2026, 10, 25, 0, 1).toISOString())];
""")
    assert out == [False, True]


def test_s06_off_by_default_and_unsupported_browsers_say_so() -> None:
    out = run(
        "return [NM.reminders.settings(), NM.reminders.supported(), NM.reminders.permission()];"
    )
    assert out == [{"on": False, "lead": 10}, False, "unsupported"]


_ON = """
globalThis.localStorage = { getItem: function () { return JSON.stringify({ on: true, lead: 10 }); }, setItem: function () {} };
window.Notification = function () {}; window.Notification.permission = "granted";
var calls = 0; NM.api = function () { calls += 1; return Promise.resolve({ items: [] }); };
var granted = [];
"""


def test_a_tab_without_the_reminder_lock_does_not_poll() -> None:
    out = run(
        _ON
        + """
globalThis.navigator = { locks: { request: function (name, cb) { granted.push(cb); return new Promise(function () {}); } } };
NM.reminders.start();
var before = calls;
granted[0]();
return [before, calls, granted.length];
"""
    )
    assert out == [0, 1, 1]


def test_without_the_locks_api_every_tab_still_polls() -> None:
    out = run(_ON + "globalThis.navigator = {}; NM.reminders.start(); return calls;")
    assert out == 1


def test_s05b_midnight_and_the_shown_time_are_on_the_server_clock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Browser in Los Angeles, server in Auckland: a date-only due (Auckland midnight) is not a time."""
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    out = run("""
document.querySelector = function (s) { return s.indexOf('server-zone') >= 0 ? { content: 'Pacific/Auckland' } : null; };
var aucklandMidnight = "2026-11-25T11:00:00Z", aucklandNine = "2026-11-25T20:00:00Z";
return [NM.reminders.hasTime(aucklandMidnight), NM.reminders.hasTime(aucklandNine), NM.clockIn(new Date(aucklandNine))];
""")
    assert out == [False, True, "09:00"]
