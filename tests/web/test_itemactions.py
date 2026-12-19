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
var server = { calls: [], refuse: {}, failWake: false, items: {} };
var item = function (id) { return server.items[id] || (server.items[id] = { snoozed_until: null, done: false, archived: false, source: "local" }); };
var FIELD = { snooze: "snoozed_until", wake: "snoozed_until", complete: "done", reopen: "done", archive: "archived", restore: "archived" };
NM.api = function (path, opts) {
  var body = opts && opts.body;
  if (path !== "/api/v1/items/bulk" || !body || !body.ids) return Promise.reject(new Error("unexpected " + path));
  server.calls.push({ path: path, body: body, label: body.ids.map(function (id) { return id + "/" + (body.action === "wake" ? "unsnooze" : body.action); }).join(",") });
  if (body.action === "wake" && server.failWake) return Promise.reject(new Error("boom"));
  var results = body.ids.map(function (id) {
    var it = item(id), field = FIELD[body.action];
    if (server.refuse[id]) return { id: id, source: it.source, ok: false, error: { code: "read_only", message: server.refuse[id] } };
    var previous = {}; previous[field] = it[field];
    it[field] = { snooze: body.until, wake: null, complete: true, reopen: false, archive: true, restore: false }[body.action];
    var made = body.action === "complete" && it.next_due ? { next_due: it.next_due } : {};
    return Object.assign({ id: id, source: it.source, ok: true, previous: previous }, made);
  });
  return Promise.resolve({ matched: results.length, results: results });
};
var at = function (ms) { return new Date(Date.now() + ms); };
var paths = function () { return server.calls.map(function (c) { return c.label; }); };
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
    assert out["undone"] == ["a", "c"] and out["calls"] == ["a/unsnooze,c/unsnooze"]


def test_s05_undo_restores_an_earlier_snooze_that_is_still_in_the_future() -> None:
    out = run("""
var prev = at(3 * 86400000).toISOString();
item("a").snoozed_until = prev;
var r = await NM.itemActions.snooze([{ id: "a" }], at(86400000));
server.calls.length = 0;
await r.undo();
return { prev: prev, call: server.calls[0].label, until: server.calls[0].body.until };
""")
    assert out["call"] == "a/snooze" and out["until"] == out["prev"]


def test_s06_an_expired_earlier_snooze_wakes_the_item_instead() -> None:
    out = run("""
item("a").snoozed_until = at(-60000).toISOString();
var r = await NM.itemActions.snooze([{ id: "a" }], at(86400000));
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
server.failWake = true;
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


def test_b9_run_is_one_call_and_undo_reverses_only_what_changed() -> None:
    out = run("""
server.refuse.b = "read only";
var r = await NM.itemActions.run("archive", ["a", "b", "c"]);
var forward = paths();
server.calls.length = 0;
await r.undo();
return { forward: forward, ok: r.ok.slice().sort(), failed: r.failed.map(function (f) { return f.id + ":" + f.error.code; }), back: paths() };
""")
    assert out["forward"] == ["a/archive,b/archive,c/archive"]
    assert out["ok"] == ["a", "c"] and out["failed"] == ["b:read_only"]
    assert out["back"] == ["a/restore,c/restore"]


def test_b9_every_kind_has_a_reverse() -> None:
    out = run("""
var k = NM.itemActions.KINDS, back = {};
Object.keys(k).forEach(function (n) { back[n] = k[n].back; });
return back;
""")
    assert out == {"done": "undone", "undone": "done", "archive": "restore", "restore": "archive"}


def test_done_and_its_undo_are_one_bulk_call_each() -> None:
    out = run("""
var r = await NM.itemActions.run("done", ["a"]);
await r.undo();
return server.calls.map(function (c) { return { path: c.path, body: c.body }; });
""")
    assert out == [
        {"path": "/api/v1/items/bulk", "body": {"ids": ["a"], "action": "complete"}},
        {"path": "/api/v1/items/bulk", "body": {"ids": ["a"], "action": "reopen"}},
    ]


def test_a_refusal_that_can_help_to_retry_is_retryable() -> None:
    out = run("""
var r = await NM.itemActions.run("done", ["a"]);
NM.api = function () { return Promise.resolve({ results: [{ id: "b", source: "local", ok: false, error: { code: "time_budget", message: "ran out of time" } }] }); };
var later = await NM.itemActions.run("done", ["b"]);
return { retry: NM.isRetryable(later.failed[0].error), message: later.failed[0].error.message };
""")
    assert out == {"retry": True, "message": "ran out of time"}


def test_undo_restores_each_item_to_its_own_earlier_snooze_in_one_call_per_value() -> None:
    out = run("""
var later = at(3 * 86400000).toISOString();
item("a").snoozed_until = later;
item("b").snoozed_until = later;
var r = await NM.itemActions.snooze(["a", "b", "c"], at(86400000));
server.calls.length = 0;
await r.undo();
return server.calls.map(function (c) { return c.body.action + ":" + c.body.ids.join("+") + ":" + (c.body.until === later); });
""")
    assert sorted(out) == ["snooze:a+b:true", "wake:c:false"]


def test_b9_report_names_count_failures_and_offers_undo_only_for_changes() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
NM.reportError = function (err) { toasts.push({ error: err.message }); };
var r = await NM.itemActions.run("done", ["a"]);
NM.itemActions.report(r, function () {});
NM.itemActions.report(r, function () {}, { countLabel: "task" });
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
var r = await NM.itemActions.run("done", ["a"]);
NM.itemActions.report(r, function () {}, { title: "Call [Sam](http://x)", countLabel: true });
var two = await NM.itemActions.run("archive", ["a", "b"]);
NM.itemActions.report(two, function () {}, { title: "ignored for two" });
return toasts;
""")
    assert out == [
        {"text": "Completed: Call Sam", "undo": True},
        {"text": "Archived 2 items", "undo": True},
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
item("a").source = "oneway";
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


TICK = """
var sent = [];
NM.server = { items: { checkTaskLine: function (id, body) { sent.push([id, body]); return box.fail ? Promise.reject(box.fail) : Promise.resolve({ ok: true }); } } };
var box = { checked: true, disabled: false, attrs: { "data-task-line": "2" }, getAttribute: function (k) { return this.attrs[k] === undefined ? null : this.attrs[k]; } };
"""


def test_a_tick_asks_for_the_state_the_box_now_shows() -> None:
    out = run(
        TICK
        + """
var during;
var p = NM.itemActions.tickLine("n1", box, "v1");
during = box.disabled;
await p;
return { sent: sent, during: during, after: box.disabled };
"""
    )
    assert out == {
        "sent": [["n1", {"line": 2, "checked": True, "expected_updated_at": "v1"}]],
        "during": True,
        "after": False,
    }


def test_unticking_sends_unchecked_and_a_box_without_a_line_sends_nothing() -> None:
    out = run(
        TICK
        + """
box.checked = false;
await NM.itemActions.tickLine("n1", box, "v1");
var plain = { checked: true, getAttribute: function () { return null; } };
return { sent: sent.map(function (s) { return s[1].checked; }), plain: NM.itemActions.tickLine("n1", plain, "v1") };
"""
    )
    assert out == {"sent": [False], "plain": None}


def test_a_refused_tick_rejects_and_frees_the_box() -> None:
    out = run(
        TICK
        + """
box.fail = Object.assign(new Error("changed"), { status: 409 });
var status = await NM.itemActions.tickLine("n1", box, "v1").then(function () { return "ok"; }, function (e) { return e.status; });
return { status: status, disabled: box.disabled };
"""
    )
    assert out == {"status": 409, "disabled": False}


def test_completing_a_repeating_task_says_when_the_next_one_is_due() -> None:
    out = run("""
var toasts = [];
NM.toast = function (text, fn) { toasts.push({ text: text, undo: !!fn }); };
item("w").next_due = new Date(Date.now() + 86400000).toISOString();
item("v").next_due = "2031-03-04T09:00:00Z";
var r = await NM.itemActions.run("done", ["w"]);
NM.itemActions.report(r, function () {}, { title: "Water plants" });
var later = await NM.itemActions.run("done", ["v"]);
NM.itemActions.report(later, function () {}, { title: "Pay rent" });
var two = await NM.itemActions.run("done", ["x", "y"]);
NM.itemActions.report(two, function () {}, {});
return toasts;
""")
    assert out == [
        {"text": "Completed: Water plants. Next one due tomorrow.", "undo": True},
        {"text": "Completed: Pay rent. Next one due Tue 4 Mar.", "undo": True},
        {"text": "Completed 2 items", "undo": True},
    ]
