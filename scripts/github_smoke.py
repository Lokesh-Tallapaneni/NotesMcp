"""Manual smoke test for the GitHubAdapter against a real repo.

Usage:
    NOTESMCP_GITHUB_TOKEN=ghp_xxx \\
    NOTESMCP_GITHUB_OWNER=you \\
    NOTESMCP_GITHUB_REPO=your-smoke-repo \\
        uv run python scripts/github_smoke.py

This script:
  1. Opens the adapter (auth probe).
  2. Pulls everything via sync().
  3. Creates a label, a milestone, and an issue.
  4. Toggles the issue to done and back.
  5. Archives the issue (cache-only).
  6. Prints sync_status() at the end.

Each step prints what it did. Re-running is safe (creates new issues each time;
old ones remain on GitHub).

Requires a real GitHub repo. Don't run against repos with significant traffic
unless you want extra labels/issues/milestones lying around.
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

from notesmcp.adapters.github import GitHubAdapter
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, Project


def _now() -> datetime:
    return datetime.now(UTC)


async def smoke() -> int:
    token = os.environ.get("NOTESMCP_GITHUB_TOKEN")
    owner = os.environ.get("NOTESMCP_GITHUB_OWNER")
    repo = os.environ.get("NOTESMCP_GITHUB_REPO")
    if not (token and owner and repo):
        print(
            "Missing required env vars: NOTESMCP_GITHUB_TOKEN, NOTESMCP_GITHUB_OWNER, "
            "NOTESMCP_GITHUB_REPO",
            file=sys.stderr,
        )
        return 2

    cache_path = Path(tempfile.mkdtemp(prefix="ghsmoke_")) / "cache.db"
    print(f"[1] cache_path = {cache_path}")

    adapter = GitHubAdapter(
        token=token, owner=owner, repo=repo, cache_path=cache_path
    )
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

        print(f"[5] creating milestone 'smoke-{suffix}'...")
        project = Project(
            id=new_project_id(),
            name=f"smoke-{suffix}",
            parent_id=None,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
        await adapter.create_project(project)
        print(f"    milestone id = {project.id}")

        print(f"[6] creating issue 'smoke {suffix}'...")
        item = Item(
            id=new_item_id(),
            title=f"smoke {suffix}",
            body="Created by github_smoke.py",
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
        print(f"    issue id = {item.id}")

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

    print("[DONE] github smoke OK")
    return 0


def main() -> None:
    sys.exit(asyncio.run(smoke()))


if __name__ == "__main__":
    main()
