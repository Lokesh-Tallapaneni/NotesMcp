"""Manual smoke test for the TodoistAdapter against a real account.

Usage:
    NOTESMCP_TODOIST_TOKEN=td_xxx uv run python scripts/todoist_smoke.py

This script:
  1. Opens the adapter (auth probe).
  2. Pulls everything via sync().
  3. Creates a label, a project, and a task.
  4. Toggles the task to done and back.
  5. Archives the task (cache-only) and prints sync_status() at the end.

Each step prints what it did. Re-running is safe (creates new artifacts each
time; old ones remain in your Todoist account).

WARNING: This hits your real Todoist account. Use it with a dedicated personal
account or be ready to clean up the artifacts (project / task / label).
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from notesmcp.adapters.todoist import TodoistAdapter
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, Project


def _now() -> datetime:
    return datetime.now(UTC)


async def smoke() -> int:
    token = os.environ.get("NOTESMCP_TODOIST_TOKEN")
    if not token:
        print(
            "Missing required env var: NOTESMCP_TODOIST_TOKEN",
            file=sys.stderr,
        )
        return 2

    cache_path = Path(tempfile.mkdtemp(prefix="tdsmoke_")) / "cache.db"
    print(f"[1] cache_path = {cache_path}")

    adapter = TodoistAdapter(token=token, cache_path=cache_path)
    await adapter.open()
    try:
        print("[2] adapter open OK")

        print("[3] initial sync...")
        t0 = time.monotonic()
        await adapter.sync()
        print(f"    sync took {time.monotonic() - t0:.2f}s")

        suffix = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")

        print("[4] creating label 'notesmcp-smoke'...")
        tag = await adapter.get_or_create_tag("notesmcp-smoke")
        print(f"    label id = {tag.id}")

        print(f"[5] creating project 'smoke-{suffix}'...")
        project = Project(
            id=new_project_id(),
            name=f"smoke-{suffix}",
            parent_id=None,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
        await adapter.create_project(project)
        print(f"    project id = {project.id}")

        print(f"[6] creating task 'smoke {suffix}'...")
        item = Item(
            id=new_item_id(),
            title=f"smoke {suffix}",
            body="Created by todoist_smoke.py",
            is_task=True,
            done=False,
            done_at=None,
            due_at=None,
            snoozed_until=None,
            project_id=project.id,
            tag_ids=frozenset({tag.id}),
            created_at=_now(),
            updated_at=_now(),
            archived=False,
        )
        await adapter.create_item(item)
        print(f"    task id = {item.id}")

        print("[7] marking done...")
        done = replace(item, done=True, done_at=_now(), updated_at=_now())
        await adapter.update_item(done)
        roundtrip = await adapter.get_item(item.id)
        assert roundtrip.done, "expected done=True after mark-done"
        print("    OK")

        print("[8] marking undone...")
        undone = replace(roundtrip, done=False, done_at=None, updated_at=_now())
        await adapter.update_item(undone)
        roundtrip = await adapter.get_item(item.id)
        assert not roundtrip.done, "expected done=False after mark-undone"
        print("    OK")

        print("[9] archive (cache-only)...")
        await adapter.archive_item(item.id)
        roundtrip = await adapter.get_item(item.id)
        assert roundtrip.archived, "expected archived=True"
        print("    OK")

        print("[10] sync_status:")
        status = await adapter.sync_status()
        for k, v in status.items():
            print(f"     {k}: {v}")
    finally:
        await adapter.close()

    print("[DONE] todoist smoke OK")
    return 0


def main() -> None:
    sys.exit(asyncio.run(smoke()))


if __name__ == "__main__":
    main()
