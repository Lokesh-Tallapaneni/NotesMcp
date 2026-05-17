"""End-to-end feature smoke for NotesMCP v1.

Drives the same `Tools` class that the MCP server exposes, against a real
SQLite adapter at a caller-supplied path. Covers spec §7 (every tool) and
the related error/validation paths.

Usage:
    python scripts/feature_smoke.py <db_path>
"""

from __future__ import annotations

import sys
from pathlib import Path

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.core.services import ItemService
from notesmcp.mcp_server.tools import ToolError, build_tools


def _hdr(label: str) -> None:
    print(f"\n--- {label} ---")


def _ok(msg: str) -> None:
    print(f"  OK  {msg}")


def _expect_error(code: str, fn, *args, **kwargs) -> None:
    try:
        fn(*args, **kwargs)
    except ToolError as e:
        assert e.code == code, f"expected code={code}, got {e.code} ({e.message})"
        _ok(f"raises {code}: {e.message}")
        return
    raise AssertionError(f"expected ToolError({code}), got success")


def main(db_path: Path) -> int:
    adapter = SQLiteAdapter(path=db_path)
    adapter.open()
    adapter.migrate()
    svc = ItemService(adapter=adapter)
    t = build_tools(svc)

    try:
        _hdr("Capture: add_item with body -> title derived")
        n = t.add_item(body="Buy milk\n\nAnd eggs.")
        assert n["title"] == "Buy milk"
        assert n["is_task"] is False
        _ok(f"note '{n['title']}' id={n['id'][:8]}")

        _hdr("Capture: add_item with tags + is_task")
        a = t.add_item(title="ship release", is_task=True, tags=["work", "p1"])
        assert a["is_task"] is True
        assert len(a["tag_ids"]) == 2
        _ok(f"task '{a['title']}' tag_ids={len(a['tag_ids'])}")

        _hdr("Capture: validation - oversize title")
        _expect_error("validation", t.add_item, title="x" * 500)

        _hdr("Capture: validation - no title or body")
        _expect_error("validation", t.add_item)

        _hdr("Edit: update_item replaces fields")
        u = t.update_item(item_id=n["id"], title="Buy milk + eggs")
        assert u["title"] == "Buy milk + eggs"
        _ok(f"renamed -> '{u['title']}'")

        _hdr("Edit: set_body only changes body")
        u = t.set_body(item_id=n["id"], body="# Heading\n\nlong note body with **markdown**.")
        assert u["body"].startswith("# Heading")
        assert u["title"] == "Buy milk + eggs"
        _ok("body updated, title preserved")

        _hdr("Task state: mark_done")
        d = t.mark_done(item_id=a["id"])
        assert d["done"] is True
        _ok("task marked done")

        _hdr("Task state: mark_done refuses on note")
        _expect_error("validation", t.mark_done, item_id=n["id"])

        _hdr("Task state: mark_undone")
        u2 = t.mark_undone(item_id=a["id"])
        assert u2["done"] is False
        _ok("task marked undone")

        _hdr("Task state: snooze ISO")
        s = t.snooze(item_id=a["id"], until="2099-01-01T09:00:00+00:00")
        assert s["snoozed_until"].startswith("2099-01-01")
        _ok(f"snoozed until {s['snoozed_until']}")

        _hdr("Task state: snooze natural language")
        s2 = t.snooze(item_id=a["id"], until="tomorrow 9am")
        assert s2["snoozed_until"] is not None
        _ok(f"snoozed (NL) until {s2['snoozed_until']}")

        _hdr("Task state: set_due")
        t.set_due(item_id=a["id"], due="2099-12-31T18:00:00+00:00")
        cleared = t.set_due(item_id=a["id"], due=None)
        assert cleared["due_at"] is None
        _ok("due set then cleared")

        _hdr("Organize: project CRUD")
        work = t.create_project(name="Work")
        backend = t.create_project(name="Backend", parent_id=work["id"])
        assert backend["parent_id"] == work["id"]
        renamed = t.rename_project(project_id=backend["id"], name="Backend Infra")
        assert renamed["name"] == "Backend Infra"
        _ok("created Work + nested 'Backend Infra'")

        _hdr("Organize: project cycle rejected")
        _expect_error(
            "cycle_detected", t.move_project, project_id=work["id"], parent_id=backend["id"]
        )

        _hdr("Organize: set_project on item")
        moved = t.set_project(item_id=a["id"], project_id=work["id"])
        assert moved["project_id"] == work["id"]
        _ok(f"item assigned to project '{work['name']}'")

        _hdr("Organize: tag add/remove")
        with_tags = t.add_tags(item_id=a["id"], tags=["urgent", "review"])
        assert len(with_tags["tag_ids"]) == 4  # work, p1, urgent, review
        less = t.remove_tags(item_id=a["id"], tags=["urgent"])
        assert len(less["tag_ids"]) == 3
        _ok("tag count: 2 -> 4 -> 3")

        _hdr("Organize: tag name normalization (lowercase + dash-case)")
        t.add_item(title="x", tags=["Some Phrase"])
        # FakeAdapter / SQLiteAdapter both normalize via service: lowercase, dash-case
        all_tags = {tag.name for tag in adapter.list_tags()}
        assert "some-phrase" in all_tags, f"got {all_tags}"
        _ok("'Some Phrase' normalized to 'some-phrase'")

        _hdr("Dependencies: add + block enforcement")
        blocker_task = t.add_item(title="design first", is_task=True)
        blocked_task = t.add_item(title="ship second", is_task=True)
        t.add_dependency(blocker_id=blocker_task["id"], blocked_id=blocked_task["id"])
        _expect_error("blocked_by_dependencies", t.mark_done, item_id=blocked_task["id"])
        _ok("blocked task refuses done")

        _hdr("Dependencies: force override")
        forced = t.mark_done(item_id=blocked_task["id"], force=True)
        assert forced["done"] is True
        _ok("force=true completes despite blockers")

        _hdr("Dependencies: cycle rejection")
        x = t.add_item(title="x", is_task=True)
        y = t.add_item(title="y", is_task=True)
        t.add_dependency(blocker_id=x["id"], blocked_id=y["id"])
        _expect_error("cycle_detected", t.add_dependency, blocker_id=y["id"], blocked_id=x["id"])

        _hdr("Dependencies: self-dependency rejected")
        _expect_error("cycle_detected", t.add_dependency, blocker_id=x["id"], blocked_id=x["id"])

        _hdr("Dependencies: remove")
        t.remove_dependency(blocker_id=x["id"], blocked_id=y["id"])
        # now y can be marked done (it's a task with no remaining blockers)
        t.mark_done(item_id=y["id"])
        _ok("dependency removed, task completable")

        _hdr("Read: find_items basic")
        res = t.find_items(limit=100)
        assert "items" in res and "truncated" in res
        _ok(f"{len(res['items'])} items, truncated={res['truncated']}")

        _hdr("Read: find_items filter by done")
        done_only = t.find_items(is_task=True, done=True, limit=100)
        for item in done_only["items"]:
            assert item["is_task"] is True
            assert item["done"] is True
        _ok(f"{len(done_only['items'])} done tasks")

        _hdr("Read: search (FTS)")
        results = t.search(text="release")
        assert any("release" in i["title"].lower() for i in results)
        _ok(f"search 'release' -> {len(results)} hit(s)")

        _hdr("Read: get_item expanded")
        expanded = t.get_item(item_id=a["id"])
        assert expanded["project_name"] == "Work"
        assert "work" in expanded["tag_names"] or "p1" in expanded["tag_names"]
        _ok(f"expanded view: project='{expanded['project_name']}' tags={expanded['tag_names']}")

        _hdr("Read: today buckets")
        today = t.today()
        assert {"overdue", "due_today", "snoozed_waking_today", "recently_done"} <= set(today)
        _ok(
            f"buckets: overdue={len(today['overdue'])} "
            f"due={len(today['due_today'])} snoozed_waking={len(today['snoozed_waking_today'])} "
            f"recent_done={len(today['recently_done'])}"
        )

        _hdr("Read: inbox (no project)")
        inbox = t.inbox()
        # items with no project_id should appear here; the unprojected note + x/y/norm
        assert all(i["project_id"] is None for i in inbox)
        _ok(f"{len(inbox)} unprojected items")

        _hdr("Read: review since")
        rev = t.review(since="2020-01-01T00:00:00+00:00")
        assert {"created", "completed", "still_open", "stale"} <= set(rev)
        _ok(
            f"review buckets: created={len(rev['created'])} "
            f"completed={len(rev['completed'])} still_open={len(rev['still_open'])}"
        )

        _hdr("Read: list_projects")
        projs = t.list_projects()
        assert {p["name"] for p in projs} == {"Work", "Backend Infra"}
        _ok(f"{len(projs)} projects")

        _hdr("Errors: not_found on get_item")
        _expect_error("not_found", t.get_item, item_id="01" + "Z" * 24)

        _hdr("Archive: archive_item")
        archived_result = t.archive_item(item_id=n["id"])
        assert archived_result == {"ok": True}
        _ok("item archived")

        _hdr("Archive: archived items hidden from find_items")
        live = t.find_items(limit=200)
        assert not any(i["id"] == n["id"] for i in live["items"])
        # but visible with include_archived
        with_archived = t.find_items(include_archived=True, limit=200)
        assert any(i["id"] == n["id"] for i in with_archived["items"])
        _ok("archived filtered by default, visible with include_archived=True")

        _hdr("Archive project (cascades to hidden items)")
        spare = t.create_project(name="Spare")
        item_in_spare = t.add_item(title="spare item", project_id=spare["id"])
        t.archive_project(project_id=spare["id"])
        listed = t.list_projects()
        assert "Spare" not in {p["name"] for p in listed}
        # item in archived project hidden from default find
        live2 = t.find_items(limit=200)
        assert not any(i["id"] == item_in_spare["id"] for i in live2["items"])
        _ok("archived project + its items hidden from defaults")

        print("\n========== ALL FEATURES VERIFIED ==========\n")
        return 0
    finally:
        adapter.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: feature_smoke.py <db_path>", file=sys.stderr)
        sys.exit(2)
    sys.exit(main(Path(sys.argv[1])))
