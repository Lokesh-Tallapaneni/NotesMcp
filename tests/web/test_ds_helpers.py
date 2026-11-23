"""The shared page helpers in ds.js, run in node with a minimal browser stand-in."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

DS = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static" / "ds.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

_HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const listeners = {};
const on = (name, fn) => { (listeners[name] = listeners[name] || []).push(fn); };
const document = { addEventListener: on, querySelector: () => null, querySelectorAll: () => [],
  getElementById: () => null, hidden: false };
const window = { addEventListener: on, location: { pathname: "/notes", search: "?x=1" } };
const ctx = { window, document, console, setTimeout, clearTimeout, setInterval, Promise, Date,
  JSON, Math, crypto: globalThis.crypto, sessionStorage: { getItem: () => null, setItem() {} } };
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.env.DS_PATH, "utf8"), ctx);
const NM = window.NM;
const run = vm.runInContext("(function (NM) { return (" + process.env.DS_EXPR + "); })", ctx);
Promise.resolve(run(NM))
  .then((out) => process.stdout.write(JSON.stringify(out === undefined ? null : out)));
"""


def run_ds(expression: str) -> Any:
    """Evaluate ``expression`` with ``NM`` in scope after loading ds.js; returns its JSON."""
    done = subprocess.run(
        ["node", "-e", _HARNESS],
        env={**os.environ, "DS_PATH": str(DS), "DS_EXPR": expression},
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_unique_keys_differ_between_calls() -> None:
    keys = run_ds("[NM.uniqueKey(), NM.uniqueKey(), NM.uniqueKey()]")
    assert len(set(keys)) == 3 and all(len(k) >= 16 for k in keys)
