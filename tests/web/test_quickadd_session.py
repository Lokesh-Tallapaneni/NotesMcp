# ruff: noqa: E501  (the embedded JavaScript scenarios keep one statement per line)
"""quickadd.js (the shared create pipeline), run in node with a scripted fake server.

Scenario ids (S01...) match claudedocs/design/A01-quick-add-pipeline.md.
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

# A fake server: records every call, resolves dates, and dedupes creates by idempotency key like the real one.
FAKE = """
var server = { calls: [], items: [], keys: {}, failNext: 0, loseAnswerNext: 0, latency: 5, dateOk: true };
NM.api = function (path, opts) {
  var body = opts && opts.body;
  server.calls.push({ path: path, body: body });
  var wait = function (fn) { return new Promise(function (res, rej) { setTimeout(function () { try { res(fn()); } catch (e) { rej(e); } }, server.latency); }); };
  if (path.indexOf("/api/v1/dates/parse") === 0) {
    return wait(function () { if (!server.dateOk) { var e = new Error("text: not a date"); e.status = 422; throw e; } return { iso: "2026-11-27T09:00:00+00:00" }; });
  }
  if (path === "/api/v1/items") {
    return wait(function () {
      if (server.failNext > 0) { server.failNext--; throw new Error("server said no"); }
      var item;
      if (body.idempotency_key && server.keys[body.idempotency_key] !== undefined) item = server.items[server.keys[body.idempotency_key]];
      else { item = { id: "i" + (server.items.length + 1), title: body.title }; server.items.push(item); if (body.idempotency_key) server.keys[body.idempotency_key] = server.items.length - 1; }
      if (server.loseAnswerNext > 0) { server.loseAnswerNext--; throw new Error("network dropped"); }
      return item;
    });
  }
  return Promise.reject(new Error("unexpected call " + path));
};
var creates = function () { return server.calls.filter(function (c) { return c.path === "/api/v1/items"; }); };
"""


def run(body: str) -> Any:
    """Evaluate an async scenario in node with ds.js + quickadd.js loaded and the fake server defined."""
    expression = "(async function () {" + FAKE + body + "})()"
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "quickadd.js"),
            "DS_EXPR": expression,
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_s01_enter_twice_in_a_hurry_creates_one_item() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      var a = qa.submit("buy milk"), b = qa.submit("buy milk");
      var ra = await a, rb = await b;
      return { creates: creates().length, items: server.items.length, same: ra.id === rb.id };
    """)
    assert out == {"creates": 1, "items": 1, "same": True}


def test_s02_a_new_text_after_success_creates_a_second_item_with_a_new_key() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("first");
      await qa.submit("second");
      var c = creates();
      return { items: server.items.length, keys: [c[0].body.idempotency_key, c[1].body.idempotency_key] };
    """)
    assert out["items"] == 2
    assert out["keys"][0] != out["keys"][1] and all(out["keys"])


def test_the_same_text_again_after_success_is_a_new_item() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("call sam");
      await qa.submit("call sam");
      return { items: server.items.length };
    """)
    assert out["items"] == 2


def test_s03_a_failure_then_a_retry_reuses_the_key_and_makes_one_item() -> None:
    out = run("""
      var qa = NM.quickAdd.session(); server.failNext = 1;
      var failed = null;
      try { await qa.submit("buy milk"); } catch (e) { failed = e.message; }
      var it = await qa.submit("buy milk");
      var c = creates();
      return { failed: failed, items: server.items.length, creates: c.length, sameKey: c[0].body.idempotency_key === c[1].body.idempotency_key, id: it.id };
    """)
    assert out["failed"] == "server said no"
    assert out["items"] == 1 and out["creates"] == 2 and out["sameKey"] is True


def test_s04_a_lost_answer_then_a_retry_still_makes_one_item() -> None:
    out = run("""
      var qa = NM.quickAdd.session(); server.loseAnswerNext = 1;
      try { await qa.submit("buy milk"); } catch (e) {}
      var it = await qa.submit("buy milk");
      return { items: server.items.length, id: it.id };
    """)
    assert out == {"items": 1, "id": "i1"}


def test_s05_editing_the_text_after_a_failure_uses_a_new_key() -> None:
    out = run("""
      var qa = NM.quickAdd.session(); server.failNext = 1;
      try { await qa.submit("buy milk"); } catch (e) {}
      await qa.submit("buy oat milk");
      var c = creates();
      return { items: server.items.length, differ: c[0].body.idempotency_key !== c[1].body.idempotency_key };
    """)
    assert out == {"items": 1, "differ": True}


def test_s06_a_dated_tagged_prioritised_capture_is_one_request() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("Call Sam fri #payments !high");
      var c = creates()[0].body;
      return { creates: creates().length, other: server.calls.filter(function (x) { return x.path !== "/api/v1/items" && x.path.indexOf("/api/v1/dates/parse") !== 0; }).length, body: c };
    """)
    assert out["creates"] == 1 and out["other"] == 0
    body = out["body"]
    assert body["title"] == "Call Sam"
    assert body["tags"] == ["payments"]
    assert body["priority"] == "high"
    assert body["due"] == "2026-11-27T09:00:00+00:00"
    assert body["is_task"] is True and body["idempotency_key"]


def test_a_repeating_task_is_created_with_its_repeat_in_one_request() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("Water plants every 2 days");
      await qa.submit("Standup notes every weekday", { isTask: false });
      return { calls: server.calls.map(function (c) { return c.path; }), task: creates()[0].body, note: creates()[1].body };
    """)
    assert out["calls"] == ["/api/v1/items", "/api/v1/items"]
    assert out["task"]["title"] == "Water plants" and out["task"]["repeat"] == "every 2 days"
    assert "repeat" not in out["note"]


def test_s07_an_unresolvable_date_word_stays_in_the_title() -> None:
    out = run("""
      server.dateOk = false;
      var qa = NM.quickAdd.session();
      await qa.submit("meet fri");
      return creates()[0].body;
    """)
    assert out["title"] == "meet fri"
    assert "due" not in out


def test_s08_a_title_made_only_of_tokens_falls_back_to_the_raw_text() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("#x");
      return creates()[0].body;
    """)
    assert out["title"] == "#x"
    assert out["tags"] == ["x"]


@pytest.mark.parametrize("text", ["", "   ", "\t\n"])
def test_s09_empty_input_makes_no_request(text: str) -> None:
    out = run(f"""
      var qa = NM.quickAdd.session();
      var r = await qa.submit({json.dumps(text)});
      return {{ r: r, calls: server.calls.length }};
    """)
    assert out == {"r": None, "calls": 0}


def test_s16_two_sessions_with_the_same_text_make_two_items() -> None:
    out = run("""
      var a = NM.quickAdd.session(), b = NM.quickAdd.session();
      await Promise.all([a.submit("same"), b.submit("same")]);
      var c = creates();
      return { items: server.items.length, differ: c[0].body.idempotency_key !== c[1].body.idempotency_key };
    """)
    assert out == {"items": 2, "differ": True}


def test_busy_is_true_only_while_a_request_is_in_flight() -> None:
    out = run("""
      var qa = NM.quickAdd.session(), seen = [qa.busy()];
      var p = qa.submit("x"); seen.push(qa.busy());
      await p; seen.push(qa.busy());
      server.failNext = 1;
      try { await qa.submit("y"); } catch (e) {} seen.push(qa.busy());
      return seen;
    """)
    assert out == [False, True, False, False]


def test_options_reach_the_request_and_ignored_tokens_stay_in_the_title() -> None:
    out = run("""
      var qa = NM.quickAdd.session();
      await qa.submit("write report fri #work", { body: "details", isTask: false, projectId: "p1", ignored: ["fri", "#work"] });
      return creates()[0].body;
    """)
    assert out["title"] == "write report fri #work"
    assert out["body"] == "details" and out["is_task"] is False and out["project_id"] == "p1"
    assert "due" not in out and "tags" not in out


def test_reset_gives_the_next_request_a_fresh_key() -> None:
    out = run("""
      var qa = NM.quickAdd.session(); server.failNext = 2;
      try { await qa.submit("x"); } catch (e) {}
      qa.reset();
      try { await qa.submit("x"); } catch (e) {}
      var c = creates();
      return { differ: c[0].body.idempotency_key !== c[1].body.idempotency_key };
    """)
    assert out == {"differ": True}


def test_busy_ui_marks_the_form_without_disabling_the_text_field() -> None:
    out = run("""
      var attrs = {}, buttons = [{ disabled: false }, { disabled: false }];
      var form = { setAttribute: function (k, v) { attrs[k] = v; }, removeAttribute: function (k) { delete attrs[k]; }, querySelectorAll: function () { return buttons; } };
      var input = { readOnly: false, disabled: false };
      NM.quickAdd.busyUi(form, input, true);
      var during = { attrs: JSON.parse(JSON.stringify(attrs)), readOnly: input.readOnly, disabled: input.disabled, buttons: buttons.map(function (b) { return b.disabled; }) };
      NM.quickAdd.busyUi(form, input, false);
      var after = { attrs: JSON.parse(JSON.stringify(attrs)), readOnly: input.readOnly, buttons: buttons.map(function (b) { return b.disabled; }) };
      NM.quickAdd.busyUi(null, null, true);
      return { during: during, after: after };
    """)
    assert out["during"] == {
        "attrs": {"aria-busy": "true"},
        "readOnly": True,
        "disabled": False,
        "buttons": [True, True],
    }
    assert out["after"] == {"attrs": {}, "readOnly": False, "buttons": [False, False]}


@pytest.mark.parametrize(
    ("date_ok", "title", "due"),
    [
        (True, 'Call Sam project:"Garden x"', "2026-11-27T09:00:00+00:00"),
        (False, 'Call Sam project:"Garden tomorrow x"', None),
    ],
)
def test_a_date_word_freed_by_an_unknown_project_is_resolved_or_kept(
    date_ok: bool, title: str, due: str | None
) -> None:
    # With no such project the project word stays as typed, which brings "tomorrow" back into the text.
    out = run(
        "NM.captureProjects = function () { return Promise.resolve([]); };"
        f" server.dateOk = {json.dumps(date_ok)};"
        " var p = await NM.quickAdd.prepare('Call Sam project:\"Garden tomorrow x\"');"
        " return { title: p.request.title, due: p.request.due || null };"
    )
    assert out == {"title": title, "due": due}
