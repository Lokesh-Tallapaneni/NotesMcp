"""Manual smoke test for the AzureDevOpsAdapter against a real account.

Usage:
    NOTESMCP_AZURE_ORG=myorg \\
    NOTESMCP_AZURE_PROJECT=myproject \\
    NOTESMCP_AZURE_TOKEN=pat_xxx \\
    uv run python scripts/azure_smoke.py

This script:
  1. Resolves a temp cache path.
  2. Opens the adapter (auth probe + state load).
  3. Pulls everything via sync().
  4. Creates a smoke area path (project).
  5. Creates a work item under that area path.
  6. Marks the work item done.
  7. Marks the work item undone.
  8. Archives the work item (cache-only).
  9. Fetches the work item and verifies archived=True.
  10. Prints sync_status().

Each step prints what it did. Re-running creates new artifacts each time.

WARNING: This hits your real Azure DevOps organization. It creates real work
items and area paths under the configured project. Use a sandbox project or be
ready to clean up the artifacts.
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

from notesmcp.adapters.azure import AzureDevOpsAdapter
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, Project


def _now() -> datetime:
    return datetime.now(UTC)


async def smoke() -> int:
    org = os.environ.get("NOTESMCP_AZURE_ORG")
    project = os.environ.get("NOTESMCP_AZURE_PROJECT")
    token = os.environ.get("NOTESMCP_AZURE_TOKEN")

    missing = [
        name
        for name, val in [
            ("NOTESMCP_AZURE_ORG", org),
            ("NOTESMCP_AZURE_PROJECT", project),
            ("NOTESMCP_AZURE_TOKEN", token),
        ]
        if not val
    ]
    if missing:
        print(f"Missing required env vars: {', '.join(missing)}", file=sys.stderr)
        return 2

    assert org is not None and project is not None and token is not None

    cache_path = Path(tempfile.mkdtemp(prefix="azsmoke_")) / "cache.db"
    print(f"[1] cache_path = {cache_path}")

    adapter = AzureDevOpsAdapter(org=org, project=project, token=token, cache_path=cache_path)
    await adapter.open()
    try:
        print("[2] adapter open OK")

        print("[3] initial sync...")
        t0 = time.monotonic()
        await adapter.sync()
        print(f"    sync took {time.monotonic() - t0:.2f}s")

        suffix = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")

        print(f"[4] creating area path 'smoke-area-{suffix}'...")
        proj = Project(
            id=new_project_id(),
            name=f"smoke-area-{suffix}",
            parent_id=None,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
        await adapter.create_project(proj)
        print(f"    project id = {proj.id}")

        print(f"[5] creating work item 'smoke {suffix}'...")
        item = Item(
            id=new_item_id(),
            title=f"smoke {suffix}",
            body="Created by azure_smoke.py",
            is_task=True,
            done=False,
            done_at=None,
            due_at=None,
            snoozed_until=None,
            project_id=proj.id,
            tag_ids=frozenset(),
            created_at=_now(),
            updated_at=_now(),
            archived=False,
        )
        await adapter.create_item(item)
        print(f"    item id = {item.id}")

        print("[6] marking done...")
        done = replace(item, done=True, done_at=_now(), updated_at=_now())
        await adapter.update_item(done)
        roundtrip = await adapter.get_item(item.id)
        assert roundtrip.done, "expected done=True after mark-done"
        print("    OK")

        print("[7] marking undone...")
        undone = replace(roundtrip, done=False, done_at=None, updated_at=_now())
        await adapter.update_item(undone)
        roundtrip = await adapter.get_item(item.id)
        assert not roundtrip.done, "expected done=False after mark-undone"
        print("    OK")

        print("[8] archive (cache-only)...")
        await adapter.archive_item(item.id)
        print("    OK")

        print("[9] get_item verify archived=True...")
        roundtrip = await adapter.get_item(item.id)
        assert roundtrip.archived, "expected archived=True"
        print("    OK")

        print("[10] sync_status:")
        status = await adapter.sync_status()
        for k, v in status.items():
            print(f"     {k}: {v}")
    finally:
        await adapter.close()

    print("[DONE] azure smoke OK")
    return 0


def main() -> None:
    sys.exit(asyncio.run(smoke()))


if __name__ == "__main__":
    main()
