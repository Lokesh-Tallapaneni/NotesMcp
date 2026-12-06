# ruff: noqa: E501  (the embedded JavaScript scenarios keep one statement per line)
"""itemactions.js (shared snooze with a real Undo), run in node with a scripted fake server.

Scenario ids (S03...) match claudedocs/design/A03-snooze-undo.md.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"
HARNESS = Path(__file__).with_name("ds_harness.js")

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

FAKE = """
var server = { calls: [], refuse: {}, failUnsnooze: false };
NM.api = function (path, opts) {
  var body = opts && opts.body;
  var m = path.match(/items\/([^/]+)$/);
  if (!m || !opts || opts.method !== "PATCH" || !body || body.snoozed_until === undefined) return Promise.reject(new Error("unexpected " + path));
  var wake = body.snoozed_until === null;
  server.calls.push({ path: path, body: body, label: m[1] + "/" + (wake ? "unsnooze" : "snooze") });
  if (!wake && server.refuse[m[1]]) return Promise.reject(new Error(server.refuse[m[1]]));
  if (wake && server.failUnsnooze) return Promise.reject(new Error("boom"));
  return Promise.resolve({ id: m[1] });
};
var at = function (ms) { return new Date(Date.now() + ms); };
var paths = function () { return server.calls.map(function (c) { return c.label || c.path.replace("/api/v1/items/", ""); }); };
"""


def run(body: str) -> Any:
    expression = "(async function () {" + FAKE + body + "})()"
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "itemactions.js"),
            "DS_EXPR": expression,
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_snooze_then_undo_wakes_the_item_without_a_one_minute_snooze() -> None:
    out = run("""
var r = await NM.itemActions.snooze(["a"], at(86400000));
server.calls.length = 0;
var u = await r.undo();
return { ok: r.ok, failed: r.failed.length, undone: u.ok, calls: paths() };
""")
    assert out["ok"] == [{"id": "a", "previous": None}] and out["failed"] == 0
    assert out["undone"] == ["a"] and out["calls"] == ["a/unsnooze"]


def test_s03_undo_covers_only_the_items_that_were_snoozed() -> None:
    out = run("""
server.refuse.b = "read only";
var r = await NM.itemActions.snooze(["a", "b", "c"], at(86400000));
server.calls.length = 0;
var u = await r.undo();
return { ok: r.ok.map(function (o) { return o.id; }), failed: r.failed.map(function (f) { return f.id + ":" + f.error.message; }), undone: u.ok.sort(), calls: paths().sort() };
""")
    assert out["ok"] == ["a", "c"] and out["failed"] == ["b:read only"]
    assert out["undone"] == ["a", "c"] and out["calls"] == ["a/unsnooze", "c/unsnooze"]


def test_s05_undo_restores_an_earlier_snooze_that_is_still_in_the_future() -> None:
    out = run("""
var prev = at(3 * 86400000).toISOString();
var r = await NM.itemActions.snooze([{ id: "a", snoozed_until: prev }], at(86400000));
server.calls.length = 0;
await r.undo();
return { prev: prev, call: server.calls[0].label, until: server.calls[0].body && server.calls[0].body.snoozed_until };
""")
    assert out["call"] == "a/snooze" and out["until"] == out["prev"]


def test_s06_an_expired_earlier_snooze_wakes_the_item_instead() -> None:
    out = run("""
var r = await NM.itemActions.snooze([{ id: "a", snoozed_until: at(-60000).toISOString() }], at(86400000));
server.calls.length = 0;
await r.undo();
return paths();
""")
    assert out == ["a/unsnooze"]


def test_s07_undo_twice_is_harmless() -> None:
    out = run("""
var r = await NM.itemActions.snooze(["a"], at(86400000));
var one = await r.undo(), two = await r.undo();
return { one: one.failed.length, two: two.failed.length };
""")
    assert out == {"one": 0, "two": 0}


def test_s08_a_failing_undo_resolves_with_the_failure() -> None:
    out = run("""
var r = await NM.itemActions.snooze(["a", "b"], at(86400000));
server.failUnsnooze = true;
var u = await r.undo();
return { ok: u.ok, failed: u.failed.map(function (f) { return f.error.message; }) };
""")
    assert out["ok"] == [] and out["failed"] == ["boom", "boom"]


def test_s09_when_everything_is_refused_there_is_no_undo() -> None:
    out = run("""
server.refuse.a = "must be in the future";
var r = await NM.itemActions.snooze(["a"], at(-1000));
return { undo: r.undo, ok: r.ok.length, msg: r.failed[0].error.message };
""")
    assert out == {"undo": None, "ok": 0, "msg": "must be in the future"}


def test_report_snooze_toasts_names_failures_and_reloads_after_undo() -> None:
    out = run("""
var toasts = [], reloads = 0;
NM.toast = function (text, undo) { toasts.push({ text: text, undo: !!undo, fn: undo }); };
server.refuse.b = "read only";
var until = at(86400000);
var r = await NM.itemActions.snooze(["a", "b"], until);
NM.itemActions.reportSnooze(r, until, function () { reloads++; });
toasts[0].fn();
await new Promise(function (res) { setTimeout(res, 30); });
var none = await NM.itemActions.snooze(["b"], until);
NM.itemActions.reportSnooze(none, until, function () {});
return { first: toasts[0].text, hasUndo: toasts[0].undo, reloads: reloads, refused: toasts[1].text, refusedUndo: toasts[1].undo };
""")
    assert "1 failed (read only)" in out["first"] and out["hasUndo"] is True
    assert out["reloads"] == 1 and out["refused"] == "read only" and out["refusedUndo"] is False


# --- B9 / B7: Complete, Reopen, Archive, Restore and Copy share one implementation -------------------


def test_b9_run_calls_each_endpoint_and_undo_reverses_only_what_changed() -> None:
    out = run("""
server.refuse = {};
NM.api = function (path, opts) {
  server.calls.push({ path: path, label: path.replace("/api/v1/items/", "") + " " + opts.method + " " + JSON.stringify(opts.body) });
  if (path === "/api/v1/items/b" && opts.body.archived === true) return Promise.reject(new Error("read only"));
  return Promise.resolve({});
};
var r = await NM.itemActions.run("archive", ["a", "b", "c"]);
server.calls.length = 0;
await r.undo();
return { ok: r.ok.slice().sort(), failed: r.failed.map(function (f) { return f.id; }), back: paths().sort() };
""")
    assert out["ok"] == ["a", "c"] and out["failed"] == ["b"]
    assert out["back"] == ['a PATCH {"archived":false}', 'c PATCH {"archived":false}']


def test_b9_every_kind_has_a_reverse() -> None:
    out = run("""
var k = NM.itemActions.KINDS, back = {};
Object.keys(k).forEach(function (n) { back[n] = k[n].back; });
return back;
""")
    assert out == {"done": "undone", "undone": "done", "archive": "restore", "restore": "archive"}


def test_done_and_undone_are_one_patch_each_and_undo_reopens() -> None:
    out = run("""
var seen = [];
NM.api = function (path, opts) { seen.push({ path: path, method: opts.method, body: opts.body }); return Promise.resolve({}); };
var r = await NM.itemActions.run("done", ["a"]);
await r.undo();
return seen;
""")
    assert out == [
        {"path": "/api/v1/items/a", "method": "PATCH", "body": {"done": True}},
        {"path": "/api/v1/items/a", "method": "PATCH", "body": {"done": False}},
    ]


def test_b9_report_names_count_failures_and_offers_undo_only_for_changes() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
NM.reportError = function (err) { toasts.push({ error: err.message }); };
NM.api = function () { return Promise.resolve({}); };
var r = await NM.itemActions.run("done", ["a"]);
NM.itemActions.report(r, function () {});
NM.itemActions.report(r, function () {}, { countLabel: true });
server.refuse = {};
NM.api = function () { return Promise.reject(Object.assign(new Error("nope"), { status: 400 })); };
var bad = await NM.itemActions.run("done", ["x"]);
NM.itemActions.report(bad, function () {});
return toasts;
""")
    assert out[0] == {"text": "Completed", "undo": True}
    assert out[1] == {"text": "Completed 1 task", "undo": True}
    assert out[2] == {"error": "nope"}


def test_b9_copy_text_toasts_the_message_or_the_reason() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text) { toasts.push(text); };
navigator = { clipboard: { writeText: function () { return Promise.resolve(); } } };
await NM.copyText("x", "Link copied");
navigator = {};
await NM.copyText("x", "Link copied");
return toasts;
""")
    assert out == ["Link copied", "Clipboard is not available here"]


def test_one_task_toast_names_the_task_and_keeps_its_undo() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
NM.api = function () { return Promise.resolve({}); };
var r = await NM.itemActions.run("done", ["a"]);
NM.itemActions.report(r, function () {}, { title: "Call [Sam](http://x)", countLabel: true });
var two = await NM.itemActions.run("archive", ["a", "b"]);
NM.itemActions.report(two, function () {}, { title: "ignored for two" });
return toasts;
""")
    assert out == [
        {"text": "Completed: Call Sam", "undo": True},
        {"text": "Archived 2 tasks", "undo": True},
    ]


def test_one_snoozed_task_toast_names_the_task() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
var until = new Date(2030, 0, 3, 8, 30);
var res = await NM.itemActions.snooze(["a"], until);
NM.itemActions.reportSnooze(res, until, function () {}, true, null, "Water plants");
return toasts;
""")
    assert len(out) == 1 and out[0]["undo"] is True
    assert out[0]["text"].startswith("Snoozed until ") and out[0]["text"].endswith(
        " 08:30: Water plants"
    )


CATALOG_NO_REOPEN = json.dumps(
    {
        "providers": [
            {
                "name": "local",
                "title": "Local notes",
                "short_code": "MD",
                "hide_ref": False,
                "capabilities": [],
                "family": None,
                "can": {"done": True, "undone": True, "archive": True},
            },
            {
                "name": "oneway",
                "title": "One Way",
                "short_code": "OW",
                "hide_ref": False,
                "capabilities": ["mark_done"],
                "family": None,
                "can": {"done": True, "undone": False, "archive": False},
            },
        ],
        "states": ["ok"],
    }
)


def run_with_catalog(body: str) -> Any:
    expression = "(async function () {" + FAKE + body + "})()"
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "itemactions.js"),
            "DS_EXPR": expression,
            "DS_META": json.dumps({"source-catalog": CATALOG_NO_REOPEN}),
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_undo_is_not_offered_where_the_provider_cannot_reopen() -> None:
    out = run_with_catalog("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
NM.api = function (path) { return Promise.resolve({ id: "a", source: /\/a$/.test(path) ? "oneway" : "local" }); };
var r = await NM.itemActions.run("done", ["a"]);
NM.itemActions.report(r, function () {}, { title: "Ship it" });
var l = await NM.itemActions.run("done", ["b"]);
NM.itemActions.report(l, function () {}, { title: "Local one" });
return { toasts: toasts, undo: r.undo === null };
""")
    assert out["toasts"] == [
        {"text": "Completed: Ship it", "undo": False},
        {"text": "Completed: Local one", "undo": True},
    ]
    assert out["undo"] is True


def test_a_refusal_names_the_action_and_the_item() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push(text); };
NM.api = function () { return Promise.reject(Object.assign(new Error("One Way cannot reopen a done item."), { status: 403, code: "read_only" })); };
var bad = await NM.itemActions.run("undone", ["x"]);
NM.itemActions.report(bad, function () {}, { title: "Ship [it](http://x)" });
return toasts;
""")
    assert out == ["Could not reopen: Ship it. One Way cannot reopen a done item."]
