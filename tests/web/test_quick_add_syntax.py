# ruff: noqa: E501
"""C24: quick add reads a bare time (4pm), p1 to p4 and project:name, run in node."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
STATIC = ROOT / "src" / "notesmcp" / "web" / "static"
HARNESS = Path(__file__).with_name("ds_harness.js")


def run(body: str) -> Any:
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXPR": "(async function () {" + body + "})()",
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_a_bare_time_is_read_with_or_without_a_day() -> None:
    out = run("""
var cases = ["Call Sam tomorrow 4pm", "Call Sam at 4:30pm", "Stand-up 9:30 AM", "Call Sam tomorrow 16:00",
  "Call Sam tomorrow at 9am", "Call Sam !2pm"];
return cases.map(function (c) { var p = NM.parseCapture(c); return [p.title, p.timeWord, p.dateWord]; });
""")
    assert out == [
        ["Call Sam", "4pm", "tomorrow"],
        ["Call Sam", "4:30pm", None],
        ["Stand-up", "9:30am", None],
        ["Call Sam", "16:00", "tomorrow"],
        ["Call Sam", "9am", "tomorrow"],
        ["Call Sam", "2pm", None],
    ]


def test_numbers_that_are_not_times_stay_in_the_title() -> None:
    out = run("""
var cases = ["Read John 3:16", "Version 2:30 notes", "Buy 4 apples", "Room 13pm", "Meet at noon"];
return cases.map(function (c) { var p = NM.parseCapture(c); return [p.title, p.timeWord]; });
""")
    assert out == [
        ["Read John 3:16", None],
        ["Version 2:30 notes", None],
        ["Buy 4 apples", None],
        ["Room 13pm", None],
        ["Meet at noon", None],
    ]


def test_an_undone_bare_time_stays_as_typed() -> None:
    out = run("""
var p = NM.parseCapture("Call Sam tomorrow 4pm", ["!4pm"]);
return [p.title, p.timeWord, p.dateWord];
""")
    assert out == ["Call Sam 4pm", None, "tomorrow"]


def test_p1_to_p4_set_the_priority_and_the_word_typed_is_its_undo_token() -> None:
    out = run("""
var cases = ["Pay rent p1", "Pay rent P2", "Pay rent p3", "Pay rent p4", "Pay rent !high", "Pay rent p5", "Map p1x"];
var read = cases.map(function (c) { var p = NM.parseCapture(c); return [p.title, p.priority, p.priorityWord]; });
var undone = NM.parseCapture("Pay rent p1", ["p1"]);
return read.concat([[undone.title, undone.priority, undone.priorityWord]]);
""")
    assert out == [
        ["Pay rent", "urgent", "p1"],
        ["Pay rent", "high", "p2"],
        ["Pay rent", "medium", "p3"],
        ["Pay rent", "low", "p4"],
        ["Pay rent", "high", "!high"],
        ["Pay rent p5", None, None],
        ["Map p1x", None, None],
        ["Pay rent p1", None, None],
    ]


def test_project_word_is_lifted_out_and_matched_by_name_or_path() -> None:
    out = run("""
var projects = [
  { id: "h", name: "Home", parent_id: null }, { id: "w", name: "Work", parent_id: null },
  { id: "wa", name: "API", parent_id: "w" }, { id: "d", name: "Data", parent_id: null },
  { id: "da", name: "API", parent_id: "d" }, { id: "g", name: "Garden plans", parent_id: null },
];
var words = ["Call Sam project:Home", "Call Sam project:home", "Fix bug project:Work/API", "Fix bug project:api",
  'Dig beds project:"Garden plans"', "Dig beds project:garden-plans", "Call Sam project:Nowhere"];
return words.map(function (w) {
  var p = NM.parseCapture(w), hit = NM.captureProject(p.projectWord, projects);
  return [p.title, p.projectWord, hit ? hit.id : null];
});
""")
    assert out == [
        ["Call Sam", "Home", "h"],
        ["Call Sam", "home", "h"],
        ["Fix bug", "Work/API", "wa"],
        # Two projects are called API: the word matches neither, so the item is not filed by guess.
        ["Fix bug", "api", None],
        ["Dig beds", "Garden plans", "g"],
        ["Dig beds", "garden-plans", "g"],
        ["Call Sam", "Nowhere", None],
    ]


def test_an_undone_project_word_stays_in_the_title() -> None:
    out = run("""
var p = NM.parseCapture("Call Sam project:Home", ["project:home"]);
return [p.title, p.projectWord];
""")
    assert out == ["Call Sam project:Home", None]
