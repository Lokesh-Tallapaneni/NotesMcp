"""Project and tag pickers read every page instead of stopping at one page's limit."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

STATIC = Path(__file__).resolve().parents[2] / "src" / "notesmcp" / "web" / "static"
HARNESS = Path(__file__).with_name("ds_harness.js")
H = {"X-Requested-With": "NotesMCP"}

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")

READ_ALL = r"""
var asked = [];
NM.api = function (path) {
  asked.push(path);
  var start = Number((/cursor=c(\d+)/.exec(path) || [, "0"])[1]);
  var rows = [];
  for (var i = start; i < Math.min(start + 500, 1200); i++) rows.push({ id: "P" + i });
  var next = start + 500 < 1200 ? "c" + (start + 500) : null;
  return Promise.resolve({ items: rows, next_cursor: next, limit: 500, total: null });
};
var r = await NM.server.projects.all({ include_archived: true });
return { count: r.items.length, last: r.items[r.items.length - 1].id, asked: asked };
"""


def _run(body: str) -> Any:
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "api.js"),
            "DS_EXPR": "(async function () {" + body + "})()",
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_all_projects_follows_next_cursor_to_the_end() -> None:
    out = _run(READ_ALL)
    assert out["count"] == 1200 and out["last"] == "P1199"
    assert out["asked"] == [
        "/api/v1/projects?include_archived=true&limit=500",
        "/api/v1/projects?include_archived=true&limit=500&cursor=c500",
        "/api/v1/projects?include_archived=true&limit=500&cursor=c1000",
    ]


def test_no_page_reads_projects_with_its_own_limit() -> None:
    callers = [
        f"{js.name}: {line.strip()[:80]}"
        for js in sorted(STATIC.glob("*.js"))
        if js.name != "api.js"
        for line in js.read_text(encoding="utf-8").splitlines()
        if "projects.list(" in line
    ]
    assert callers == []


def test_all_tags_follows_next_cursor_to_the_end() -> None:
    out = _run(
        READ_ALL.replace("projects", "tags").replace(
            "NM.server.tags.all({ include_archived: true })", "NM.server.tags.all({})"
        )
    )
    assert out["count"] == 1200
    assert out["asked"][-1] == "/api/v1/tags?limit=500&cursor=c1000"


def test_the_first_urls_it_builds_are_accepted_by_the_server() -> None:
    client = TestClient(create_app(service=asyncio.run(_build_aggregator())))
    asked = (
        _run(READ_ALL)["asked"]
        + _run(
            READ_ALL.replace("projects", "tags").replace(
                "NM.server.tags.all({ include_archived: true })", "NM.server.tags.all({})"
            )
        )["asked"]
    )
    refused = [
        (url, r.status_code)
        for url in asked
        if "cursor=" not in url and (r := client.get(url, headers=H)).status_code != 200
    ]
    assert refused == []
