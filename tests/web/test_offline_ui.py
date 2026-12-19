# ruff: noqa: E501  (the embedded JavaScript scenarios keep one statement per line)
"""Network failures and the one error rule in ds.js, run in node (claudedocs/design/A04-offline-and-one-error-rule.md)."""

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


def test_s05_a_write_while_offline_is_refused_before_anything_is_sent() -> None:
    out = run("""
var sent = 0; navigator = { onLine: false }; fetch = function () { sent++; return Promise.resolve({}); };
var err = await NM.api("/api/v1/items/x/done", { body: {} }).then(function () { return null; }, function (e) { return e; });
return { sent: sent, status: err.status, code: err.code, msg: err.message };
""")
    assert out["sent"] == 0 and out["status"] == 0 and out["code"] == "offline"
    assert out["msg"] == "Can't reach the server. Check your connection and try again."


def test_a_read_while_offline_is_still_attempted() -> None:
    out = run("""
var sent = 0; navigator = { onLine: false };
fetch = function () { sent++; return Promise.resolve({ ok: true, status: 200, text: function () { return Promise.resolve('{"a":1}'); } }); };
var data = await NM.api("/api/ui/today/view");
return { sent: sent, data: data };
""")
    assert out == {"sent": 1, "data": {"a": 1}}


def test_s06_a_dropped_connection_becomes_plain_text_not_failed_to_fetch() -> None:
    out = run("""
navigator = { onLine: true };
fetch = function () { return Promise.reject(new TypeError("Failed to fetch")); };
var err = await NM.api("/api/v1/items", { body: { title: "x" } }).then(function () { return null; }, function (e) { return e; });
return { msg: err.message, status: err.status, retryable: NM.isRetryable(err) };
""")
    assert out == {
        "msg": "Can't reach the server. Check your connection and try again.",
        "status": 0,
        "retryable": True,
    }


def test_retryable_errors_are_network_rate_limit_and_server_faults_only() -> None:
    out = run("""
return [0, 400, 404, 409, 429, 500, 503].map(function (s) { return NM.isRetryable({ status: s }); });
""")
    assert out == [True, False, False, False, True, True, True]


def test_report_error_offers_retry_only_when_it_can_help() -> None:
    out = run("""
var toasts = [];
NM.toast = function (msg, fn, label) { toasts.push({ msg: msg, label: label, retry: !!fn }); };
var again = function () {};
NM.reportError({ status: 500, message: "The server had a problem." }, again);
NM.reportError({ status: 409, message: "Someone changed this." }, again);
NM.reportError({ status: 0, message: "Can't reach the server." });
return toasts;
""")
    assert out[0] == {"msg": "The server had a problem.", "label": "Retry", "retry": True}
    assert out[1]["retry"] is False and out[1]["msg"] == "Someone changed this."
    assert out[2]["retry"] is False


def test_a5_not_connected_source_error_names_the_source_in_plain_words() -> None:
    out = run("""
var text = NM.errorText(400, { code: "source_not_configured", message: "reworded", details: { source: "github" } });
var unknown = NM.errorText(400, { code: "source_not_configured", message: "source 'github' has no credentials configured" });
return { text: text, unknown: unknown };
""")
    assert out["text"] == "Connect GitHub to do this. Open Settings, then Connect."
    assert out["unknown"] == "Connect that source to do this. Open Settings, then Connect."


def test_ui004_errors_are_read_from_details_not_from_the_message() -> None:
    out = run("""
return {
  scope: NM.errorText(403, { code: "insufficient_scope", message: "x", details: { needed: "write", actual: "read" } }),
  csrf: NM.errorText(403, { code: "csrf_failed", message: "missing or invalid CSRF token" }),
  wait: NM.errorText(429, { code: "rate_limited", message: "x", details: { retry_after: 12 } }),
  field: NM.errorText(422, { code: "validation", message: "limit: Invalid value for limit: expected int", details: { field: "limit" } })
};
""")
    assert out["scope"] == (
        "This key is not allowed to do that. It needs write access; sign in with a key that has it."
    )
    assert out["csrf"] == "This page is out of date. Reload it and try again."
    assert out["wait"] == "Too many requests. Try again in 12 s."
    assert out["field"] == "limit: Invalid value for limit: expected int"


FETCH_HONORING_SIGNAL = """
navigator = { onLine: true };
var appended = [];
document.body.appendChild = function (el) { appended.push(el.id); return el; };
var hang = function (path, init) {
  return new Promise(function (res, rej) { init.signal.addEventListener("abort", function () { rej(new Error("aborted")); }); });
};
var answer = function (ms) {
  return function () { return new Promise(function (res) { setTimeout(function () { res({ ok: true, status: 200, text: function () { return Promise.resolve('{"ok":1}'); } }); }, ms); }); };
};
"""


def test_a6_a_request_with_no_answer_is_aborted_with_a_retryable_plain_error() -> None:
    out = run(
        FETCH_HONORING_SIGNAL
        + """
NM.API_TIMING = { slow: 20, abort: 60 };
fetch = hang;
var err = await NM.api("/api/ui/today/view").then(function () { return null; }, function (e) { return e; });
return { msg: err.message, code: err.code, retry: NM.isRetryable(err), slowShown: appended.indexOf("nm-slow") >= 0 };
"""
    )
    assert out == {
        "msg": "The server is taking too long to answer. Try again.",
        "code": "timeout",
        "retry": True,
        "slowShown": True,
    }


def test_a6_a_slow_but_successful_request_shows_the_note_and_returns_the_data() -> None:
    out = run(
        FETCH_HONORING_SIGNAL
        + """
NM.API_TIMING = { slow: 20, abort: 500 };
fetch = answer(80);
var data = await NM.api("/api/ui/today/view");
return { data: data, slowShown: appended.indexOf("nm-slow") >= 0 };
"""
    )
    assert out == {"data": {"ok": 1}, "slowShown": True}


def test_a6_a_fast_request_never_shows_the_note() -> None:
    out = run(
        FETCH_HONORING_SIGNAL
        + """
NM.API_TIMING = { slow: 50, abort: 500 };
fetch = answer(5);
await NM.api("/api/ui/today/view");
await new Promise(function (r) { setTimeout(r, 120); });
return appended.indexOf("nm-slow") >= 0;
"""
    )
    assert out is False


def test_a6_a_zero_limit_turns_the_timeout_off_for_long_requests() -> None:
    out = run(
        FETCH_HONORING_SIGNAL
        + """
NM.API_TIMING = { slow: 10, abort: 30 };
fetch = answer(100);
var data = await NM.api("/api/v1/attachments", { body: {}, timeoutMs: 0 });
return { data: data, slowShown: appended.indexOf("nm-slow") >= 0 };
"""
    )
    assert out == {"data": {"ok": 1}, "slowShown": False}


def test_a7_review_vocabulary_and_singular_plural_sentence() -> None:
    out = run("""
return { one: NM.REVIEW.pending(1), many: NM.REVIEW.pending(3), state: NM.REVIEW.state, mode: NM.REVIEW.mode };
""")
    assert out["one"] == "1 agent change is applied and needs your Keep or Revert."
    assert out["many"] == "3 agent changes are applied and need your Keep or Revert."
    assert out["state"] == "Applied · Keep or Revert" and out["mode"] == "Apply, let me check"


def test_a7_no_page_script_uses_the_old_review_wording() -> None:
    # Review is Keep or Revert; "Undo" stays the toast's word for your own last action (UX-001).
    banned = (
        "waiting for your review",
        "waiting for review",
        ">Accept<",
        "Keep or Undo",
        '"Undone"',
    )
    offenders = []
    for js in sorted(STATIC.glob("*.js")):
        text = js.read_text(encoding="utf-8")
        offenders += [f"{js.name}: {b}" for b in banned if b in text]
    assert offenders == []


def test_b8_a_too_long_field_reads_as_a_sentence_with_the_limit() -> None:
    out = run("""
return NM.errorText(400, { code: "validation", message: "body: must be <= 262144 bytes (got 300000)" });
""")
    assert out == (
        "The notes are too long: up to 256 KB are allowed, and this is 293 KB. Shorten it and try again."
    )


def test_b8_busy_mark_appears_only_after_300_ms_and_clears() -> None:
    out = run("""
var el = { attrs: {}, setAttribute: function (k, v) { this.attrs[k] = v; }, removeAttribute: function (k) { delete this.attrs[k]; } };
var fast = NM.withBusy(el, new Promise(function (r) { setTimeout(r, 50); }));
await fast;
var afterFast = JSON.stringify(el.attrs);
var slow = NM.withBusy(el, new Promise(function (r) { setTimeout(r, 450); }));
await new Promise(function (r) { setTimeout(r, 350); });
var during = JSON.stringify(el.attrs);
await slow;
return { afterFast: afterFast, during: during, after: JSON.stringify(el.attrs) };
""")
    assert out == {"afterFast": "{}", "during": '{"aria-busy":"true"}', "after": "{}"}


def test_b8_saved_note_shows_then_restores_the_earlier_text() -> None:
    out = run("""
var el = { id: "saved", textContent: "Last changed by you" };
NM.savedNote(el, "Saved");
var shown = el.textContent;
await new Promise(function (r) { setTimeout(r, 2700); });
return { shown: shown, after: el.textContent };
""")
    assert out == {"shown": "Saved", "after": "Last changed by you"}


def test_c5_the_updated_notice_shows_once_per_release_and_never_to_a_new_browser() -> None:
    out = run("""
var store = (function () { var d = {}; return { getItem: function (k) { return k in d ? d[k] : null; }, setItem: function (k, v) { d[k] = v; } }; })();
var about = { release: "2026-11 round", notes: ["a", "b"] };
var first = NM.whatsNew(about, store);
var again = NM.whatsNew(about, store);
store.setItem(NM.WHATS_NEW_KEY, "older release");
var updated = NM.whatsNew(about, store);
var noNotes = NM.whatsNew({ release: "x", notes: [] }, store);
return [first, again, updated, noNotes];
""")
    assert out == [False, False, True, False]


@pytest.mark.parametrize(
    ("nav", "mac"),
    [
        ('{ platform: "MacIntel" }', True),
        ('{ platform: "iPhone" }', True),
        ('{ platform: "Win32" }', False),
        ('{ platform: "Linux x86_64" }', False),
        ('{ userAgentData: { platform: "macOS" }, platform: "" }', True),
        ('{ userAgent: "Mozilla/5.0 (X11; Linux x86_64)" }', False),
        ("{}", False),
    ],
)
def test_c6_one_label_per_platform(nav: str, mac: bool) -> None:
    out = run(f"var nav = {nav}; return [NM.isMac(nav), NM.keyLabel('K', nav)];")
    assert out == [mac, "⌘K" if mac else "Ctrl K"]


def test_c7_an_expiry_reads_as_time_until_it_happens() -> None:
    out = run("""
var h = 3600 * 1000, d = 24 * h, now = Date.now();
return [NM.until(null), NM.until(new Date(now - h).toISOString()), NM.until(new Date(now + 30 * 60 * 1000 + 5000).toISOString()),
        NM.until(new Date(now + 5 * h + 5000).toISOString()), NM.until(new Date(now + 1 * d + 5000).toISOString()), NM.until(new Date(now + 29 * d + 5000).toISOString())];
""")
    assert out == ["", "expired", "in 30 min", "in 5 h", "in 1 day", "in 29 days"]


@pytest.mark.parametrize(
    ("status", "data", "expected"),
    [
        (409, {"code": "conflict"}, "conflict"),
        (409, None, "conflict"),
        (409, {"code": "already_reviewed"}, "already_reviewed"),
        (409, {"code": "cycle_detected"}, "cycle"),
        (400, {"code": "read_only", "message": "x"}, "read_only"),
        (404, None, "not_found"),
        (500, None, "server_error"),
        (401, None, "unauthorized"),
    ],
)
def test_c8_shared_situations_use_the_shared_sentences(
    status: int, data: object, expected: str
) -> None:
    out = run(f"return [NM.errorText({status}, {json.dumps(data)}), NM.ERROR_TEXT['{expected}']];")
    assert out[0] == out[1]


def test_c8_a_rate_limit_without_a_known_wait_says_so_plainly() -> None:
    out = run("return NM.errorText(429, null);")
    assert out == "Too many requests. Wait a moment and try again."


def test_c8_a_conflict_that_explains_itself_keeps_its_own_words() -> None:
    out = run(
        'return NM.errorText(409, { code: "conflict", message: "a saved view named X already exists" });'
    )
    assert out == "a saved view named X already exists"


def test_d2_changes_by_one_agent_close_together_form_one_run() -> None:
    out = run("""
var t = function (min) { return new Date(Date.UTC(2026, 10, 25, 12, 0, 0) - min * 60000).toISOString(); };
var changes = [
  { id: 1, actor: "claude", at: t(0) }, { id: 2, actor: "claude", at: t(1) }, { id: 3, actor: "claude", at: t(2.5) },
  { id: 4, actor: "claude", at: t(20) }, { id: 5, actor: "cursor", at: t(20.5) }, { id: 6, actor: "cursor", at: t(21) },
];
return NM.groupRuns(changes).map(function (r) { return [r.actor, r.changes.map(function (c) { return c.id; })]; });
""")
    assert out == [["claude", [1, 2, 3]], ["claude", [4]], ["cursor", [5, 6]]]


def test_d2_a_change_reads_as_sentences_that_name_the_values() -> None:
    out = run("""
var names = { p1: "Home" };
return [NM.diff({ project_id: [null, "p1"] }, names), NM.diff({ project_id: ["p1", null] }, names),
        NM.diff({ project_id: [null, "p9"] }, names), NM.diff({ is_task: [false, true] }), NM.diff({ tags: [["a"], ["a", "b"]] })];
""")
    assert out == [
        ["Moved to Home"],
        ["Removed from its project"],
        ["Moved to a project"],
        ["Turned into a task"],
        ["Tagged #b"],
    ]


def test_e1_capture_reads_a_repeat_phrase_and_keeps_the_rest_of_the_title() -> None:
    out = run("""
var a = NM.parseCapture("Pay rent every month #bills tomorrow");
var b = NM.parseCapture("Water plants every 3 days");
var c = NM.parseCapture("Team sync every other week");
var d = NM.parseCapture("Gym every weekday");
var e = NM.parseCapture("Weekly report");
var f = NM.parseCapture("Pay rent every month", ["every month"]);
var g = NM.parseCapture("Backup every 0 days");
var h = NM.parseCapture("Backup every 400 days");
return [a.title, a.repeat, a.dateWord, a.tags, b.repeat, b.title, c.repeat, d.repeat, e.repeat, e.title, f.repeat, f.title,
  g.repeat, g.title, h.repeat, h.title];
""")
    assert out == [
        "Pay rent", "every month", "tomorrow", ["bills"],
        "every 3 days", "Water plants", "every other week", "every weekday",
        None, "Weekly report", None, "Pay rent every month",
        None, "Backup every 0 days", None, "Backup every 400 days",
    ]  # fmt: skip


def test_e7_previews_are_plain_words() -> None:
    nl = chr(92) + "n"
    out = run(
        """
var cases = [
  "- [ ] Before launch@@- [x] Domain@@- Vendor KYC@@See [[Draft pricing page]] .",
  "# Heading@@> quoted *bold* and `code` and [a link](https://x.test)",
  "```js@@var secret = 1;@@```@@after the fence",
  "snake_case_word stays",
  "",
];
return cases.map(function (c) { return NM.plainPreview(c, 80); }).concat([NM.plainPreview("word ".repeat(50), 20)]);
""".replace("@@", nl)
    )
    assert out == [
        "Before launch Domain Vendor KYC See Draft pricing page.",
        "Heading quoted bold and code and a link",
        "after the fence",
        "snake_case_word stays",
        "",
        "word word word word…",
    ]


def test_e7_one_name_for_the_owner() -> None:
    out = run("""
return [
  NM.actorName({ actor: "local", is_agent: false, op: "update_item" }),
  NM.actorName({ actor: "system", is_agent: false, op: "add_item" }),
  NM.actorName({ actor: "system", is_agent: false, op: "purge_item" }),
  NM.actorName({ actor: "Claude Desktop", is_agent: true, op: "update_item" }),
  NM.authorChip({ actor: "Claude Desktop", is_agent: true }),
  NM.authorChip({ actor: "local", is_agent: false }),
];
""")
    assert out[:4] == ["You", "You", "NotesMCP", "Claude Desktop"]
    assert "AI · Claude Desktop" in out[4] and out[5] == ""


def test_e10_source_chips_name_the_source_and_hide_for_one_source() -> None:
    out = run("""
var unknown = NM.srcTag("github");
NM.sourceNames = ["local"];
var single = NM.srcTag("local");
NM.sourceNames = ["local", "todoist"];
return [unknown, single, NM.srcTag("todoist").indexOf("Todoist") > -1 || NM.srcTag("todoist").indexOf("todoist") > -1];
""")
    assert out == ["", "", True]
