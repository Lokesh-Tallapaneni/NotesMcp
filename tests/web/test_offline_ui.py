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
var data = await NM.api("/api/v1/today/view");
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
var text = NM.errorText(400, { code: "source_not_configured", message: "source 'github' has no credentials configured" });
var unknown = NM.errorText(400, { code: "source_not_configured", message: "something else" });
return { text: text, unknown: unknown };
""")
    assert out["text"] == "Connect GitHub to do this. Open Settings, then Connect."
    assert out["unknown"] == "Connect that source to do this. Open Settings, then Connect."
