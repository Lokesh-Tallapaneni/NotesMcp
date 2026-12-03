# ruff: noqa: E501  (the embedded JavaScript scenarios keep one statement per line)
"""NM.server (static/api.js) sends each operation with the exact method, path and body, in node with a stubbed NM.api."""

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

STUB = """
var sent = [];
NM.api = function (path, opts) { sent.push({ path: path, method: (opts && opts.method) || null, body: opts && opts.body !== undefined ? opts.body : null }); return Promise.resolve({ ok: true }); };
"""


def calls(body: str) -> list[dict[str, Any]]:
    expression = "(async function () {" + STUB + body + "; return sent; })()"
    done = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "api.js"),
            "DS_EXPR": expression,
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
    )
    assert done.returncode == 0, done.stderr
    out: list[dict[str, Any]] = json.loads(done.stdout)
    return out


def one(body: str) -> dict[str, Any]:
    sent = calls(body)
    assert len(sent) == 1, sent
    return sent[0]


def test_an_item_edit_is_a_patch_of_the_item() -> None:
    assert one("NM.server.items.edit('a:1', { due: 'x' })") == {
        "path": "/api/v1/items/a%3A1",
        "method": "PATCH",
        "body": {"due": "x"},
    }


def test_item_reads_are_gets() -> None:
    assert one("NM.server.items.get('i1')") == {
        "path": "/api/v1/items/i1",
        "method": None,
        "body": None,
    }
    assert one("NM.server.items.view('i1')") == {
        "path": "/api/v1/items/i1/view",
        "method": None,
        "body": None,
    }


def test_projects_dependencies_links_and_tags_manage_post_their_body() -> None:
    body = "{ action: 'add' }"
    assert one(f"NM.server.projects.manage({body})") == {
        "path": "/api/v1/projects/manage",
        "method": None,
        "body": {"action": "add"},
    }
    assert one(f"NM.server.dependencies.manage({body})") == {
        "path": "/api/v1/dependencies/manage",
        "method": None,
        "body": {"action": "add"},
    }
    assert one(f"NM.server.links.manage({body})") == {
        "path": "/api/v1/links/manage",
        "method": None,
        "body": {"action": "add"},
    }
    assert one(f"NM.server.tags.manage({body})") == {
        "path": "/api/v1/tags/manage",
        "method": None,
        "body": {"action": "add"},
    }


def test_find_items_takes_the_query_string() -> None:
    assert one("NM.server.queries.findItems('is_task=true&limit=5')") == {
        "path": "/api/v1/queries/find-items?is_task=true&limit=5",
        "method": None,
        "body": None,
    }


def test_a_project_path_encodes_its_id() -> None:
    assert one("NM.server.projects.view('a/b')") == {
        "path": "/api/v1/projects/a%2Fb/view",
        "method": None,
        "body": None,
    }


def test_a_put_and_a_delete_carry_their_method() -> None:
    assert one("NM.server.settings.setMe('Ann')") == {
        "path": "/api/v1/settings/me",
        "method": "PUT",
        "body": {"name": "Ann"},
    }
    assert one("NM.server.attachments.remove('z')") == {
        "path": "/api/v1/attachments/z",
        "method": "DELETE",
        "body": None,
    }


def test_url_builders_name_the_non_fetch_endpoints() -> None:
    assert calls("") == []
    urls = json.loads(
        subprocess.run(
            ["node", str(HARNESS)],
            env={
                **os.environ,
                "DS_PATH": str(STATIC / "ds.js"),
                "DS_EXTRA": str(STATIC / "api.js"),
                "DS_EXPR": "[NM.server.urls.events(), NM.server.urls.export()]",
            },
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            check=True,
        ).stdout
    )
    assert urls == ["/api/v1/events", "/api/v1/export"]
