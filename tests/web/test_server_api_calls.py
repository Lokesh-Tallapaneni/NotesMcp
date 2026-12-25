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
        "path": "/api/ui/items/i1/view",
        "method": None,
        "body": None,
    }
    # An item's relationships come with the item.
    assert one("NM.server.items.relationships('i1')") == {
        "path": "/api/v1/items/i1",
        "method": None,
        "body": None,
    }


def test_projects_are_resources() -> None:
    assert one("NM.server.projects.create('P', null)") == {
        "path": "/api/v1/projects",
        "method": None,
        "body": {"name": "P", "parent_id": None},
    }
    assert one("NM.server.projects.update('p1', { name: 'Q' })") == {
        "path": "/api/v1/projects/p1",
        "method": "PATCH",
        "body": {"name": "Q"},
    }
    assert one("NM.server.projects.archive('p1')") == {
        "path": "/api/v1/projects/p1",
        "method": "PATCH",
        "body": {"archived": True},
    }
    assert one("NM.server.projects.restore('p1')") == {
        "path": "/api/v1/projects/p1",
        "method": "PATCH",
        "body": {"archived": False},
    }


def test_dependencies_and_links_are_created_and_deleted() -> None:
    # A dependency is a link of type blocks: from must be done before to.
    assert one("NM.server.dependencies.add('a', 'b')") == {
        "path": "/api/v1/links",
        "method": None,
        "body": {"from_item_id": "a", "to_item_id": "b", "link_type": "blocks"},
    }
    assert one("NM.server.dependencies.remove('a', 'b')") == {
        "path": "/api/v1/links?from_item_id=a&to_item_id=b&link_type=blocks",
        "method": "DELETE",
        "body": None,
    }
    assert one("NM.server.links.add('a', 'b')") == {
        "path": "/api/v1/links",
        "method": None,
        "body": {"from_item_id": "a", "to_item_id": "b", "link_type": None},
    }
    assert one("NM.server.links.remove('a', 'b', 'implements')") == {
        "path": "/api/v1/links?from_item_id=a&to_item_id=b&link_type=implements",
        "method": "DELETE",
        "body": None,
    }


def test_tags_are_changed_by_id() -> None:
    assert one("NM.server.tags.create('x')") == {
        "path": "/api/v1/tags",
        "method": None,
        "body": {"name": "x"},
    }
    assert one("NM.server.tags.rename('t1', 'y')") == {
        "path": "/api/v1/tags/t1",
        "method": "PATCH",
        "body": {"name": "y"},
    }
    assert one("NM.server.tags.merge('t1', 'two')") == {
        "path": "/api/v1/tags/t1",
        "method": "PATCH",
        "body": {"name": "two"},
    }
    assert one("NM.server.tags.remove('t1')") == {
        "path": "/api/v1/tags/t1",
        "method": "DELETE",
        "body": None,
    }


def test_find_items_takes_the_query_string() -> None:
    assert one("NM.server.queries.findItems('is_task=true&limit=5')") == {
        "path": "/api/v1/queries/find-items?is_task=true&limit=5",
        "method": None,
        "body": None,
    }


def test_a_project_path_encodes_its_id() -> None:
    assert one("NM.server.projects.view('a/b')") == {
        "path": "/api/ui/projects/a%2Fb/view",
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


def _call(path: str, method: str | None, body: Any) -> dict[str, Any]:
    return {"path": path, "method": method, "body": body}


def test_pin_priority_plan_and_repeat_are_item_patches() -> None:
    item = "/api/v1/items/i1"
    assert one("NM.server.pins.pin('i1')") == _call(item, "PATCH", {"pinned": True})
    assert one("NM.server.pins.unpin('i1')") == _call(item, "PATCH", {"pinned": False})
    assert one("NM.server.items.priority('i1', 'high')") == _call(
        item, "PATCH", {"priority": "high"}
    )
    assert one("NM.server.items.repeat('i1', 'weekly')") == _call(
        item, "PATCH", {"repeat": "weekly"}
    )
    assert one("NM.server.items.plan('i1', 'tomorrow')") == _call(
        item, "PATCH", {"plan": "tomorrow", "plan_evening": False}
    )
    assert one("NM.server.items.plan('i1', 'today', true)") == _call(
        item, "PATCH", {"plan": "today", "plan_evening": True}
    )


def test_sources_are_one_read_and_one_sync() -> None:
    assert one("NM.server.sources.list()") == _call("/api/v1/sources", None, None)
    assert one("NM.server.sources.status('github')") == _call("/api/v1/sources/github", None, None)
    assert one("NM.server.sources.sync('github')") == _call(
        "/api/v1/sources/sync", None, {"source": "github", "wait": True}
    )
    assert one("NM.server.sources.sync()") == _call(
        "/api/v1/sources/sync", None, {"source": None, "wait": True}
    )
    assert one("NM.server.sources.sync('github', false)") == _call(
        "/api/v1/sources/sync", None, {"source": "github", "wait": False}
    )


def test_record_types_and_records_are_resources() -> None:
    assert one("NM.server.records.types('p1')") == _call(
        "/api/v1/record-types?project_id=p1", None, None
    )
    assert one("NM.server.records.type('p1', 'Job')") == _call(
        "/api/v1/projects/p1/record-types/Job", None, None
    )
    assert one("NM.server.records.defineType('p1', { name: 'Job' })") == _call(
        "/api/v1/record-types", None, {"project_id": "p1", "definition": {"name": "Job"}}
    )
    assert one("NM.server.records.editType('t1', { name: 'Job' }, true)") == _call(
        "/api/v1/record-types/t1",
        "PATCH",
        {"definition": {"name": "Job"}, "confirm_breaking": True},
    )
    assert (
        one("NM.server.records.editType('t1', { name: 'Job' })")["body"]["confirm_breaking"]
        is False
    )
    # Archiving one record is write_record with archived; a type's is its update.
    assert one("NM.server.records.archive('r1', true, 'p1', 'Job')") == _call(
        "/api/v1/records",
        None,
        {"project_id": "p1", "type_name": "Job", "record_id": "r1", "archived": True},
    )
    assert one("NM.server.records.archiveType('t1', false)") == _call(
        "/api/v1/record-types/t1", "PATCH", {"archived": False}
    )
    assert one("NM.server.records.remove('r1')") == _call("/api/v1/records/r1", "DELETE", None)


def test_the_all_agents_messages_are_the_messages_read_without_a_peer() -> None:
    assert one("NM.server.agents.messages(30)") == _call("/api/v1/messages?limit=30", None, None)


def _req(path: str, method: str | None = None, body: Any = None) -> dict[str, Any]:
    return {"path": "/api/v1" + path, "method": method, "body": body}


def test_assignee_and_target_ride_the_consolidated_routes() -> None:
    assert one("NM.server.items.assignee('i1', 'ann')") == _req(
        "/items/i1", "PATCH", {"assignee": "ann"}
    )
    assert one("NM.server.items.assignee('i1', null)") == _req(
        "/items/i1", "PATCH", {"assignee": None}
    )
    assert one("NM.server.projects.setTarget('p1', '2026-12-31')") == _req(
        "/projects/p1", "PATCH", {"target": "2026-12-31"}
    )
    assert one("NM.server.projects.setTarget('p1', null)") == _req(
        "/projects/p1", "PATCH", {"target": None}
    )


def test_search_reads_the_search_route() -> None:
    assert one("NM.server.queries.search('a b', 8, 'off')") == _req(
        "/queries/search?q=a%20b&limit=8&remote=off"
    )
    assert one("NM.server.queries.search('x', 50, 'auto', true)") == _req(
        "/queries/search?q=x&limit=50&remote=auto&compact=true"
    )


def test_list_reads_are_gets_with_query_strings() -> None:
    assert one("NM.server.projects.list({ include_archived: true, limit: 500 })") == _req(
        "/projects?include_archived=true&limit=500"
    )
    assert one("NM.server.projects.list({ limit: 200 })") == _req("/projects?limit=200")
    assert one("NM.server.tags.list({ cursor: 'abc' })") == _req("/tags?cursor=abc")
    assert one("NM.server.changes.pending('abc')") == _req(
        "/changes?review=pending&limit=100&cursor=abc"
    )
    assert one("NM.server.changes.pending(null)") == _req("/changes?review=pending&limit=100")
    assert one("NM.server.changes.activity(50)") == _req("/changes?days=30&limit=50")
    assert one("NM.server.items.history('i1', 20)") == _req("/changes?item_id=i1&limit=20")
    assert one("NM.server.tags.list({})") == _req("/tags")
    assert one(
        "NM.server.queries.summarize({ group_by: ['tag', 'status'], is_task: true })"
    ) == _req("/queries/summarize?group_by=tag&group_by=status&is_task=true")
    assert one("NM.server.queries.summarize({ group_by: ['source'] })") == _req(
        "/queries/summarize?group_by=source"
    )


def test_removals_use_delete_and_the_password_a_put() -> None:
    # Emptying the archive is the purge route with all, never a route of its own.
    assert one("NM.server.archive.empty('EMPTY ARCHIVE')") == _req(
        "/archive/purge", None, {"all": True, "confirm": "EMPTY ARCHIVE"}
    )
    assert one("NM.server.archive.remove(['a', 'b'])") == _req(
        "/archive/purge", None, {"ids": ["a", "b"]}
    )
    assert one("NM.server.settings.revokeApiKey('nmk_x')") == _req("/api-keys/nmk_x", "DELETE")
    assert one("NM.server.settings.revokeSessions()") == _req("/settings/sessions", "DELETE")
    assert one("NM.server.settings.setSignInPassword({ password: 'p' })") == _req(
        "/settings/sign-in-password", "PUT", {"password": "p"}
    )


def test_the_removed_client_methods_are_gone() -> None:
    gone = [
        "pins.list",
        "agents.thread",
        "sources.syncSource",
        "sources.syncAllAndWait",
        "records.createType",
        "records.saveType",
    ]
    checks = ", ".join(f"typeof NM.server.{name}" for name in gone)
    out = subprocess.run(
        ["node", str(HARNESS)],
        env={
            **os.environ,
            "DS_PATH": str(STATIC / "ds.js"),
            "DS_EXTRA": str(STATIC / "api.js"),
            "DS_EXPR": f"[{checks}]",
        },
        capture_output=True,
        text=True,
        timeout=30,
        encoding="utf-8",
        check=True,
    ).stdout
    assert json.loads(out) == ["undefined"] * len(gone)
