"""Manual smoke test for the S3Adapter against a real account.

Usage:
    NOTESMCP_S3_BUCKET=your-bucket \\
    NOTESMCP_S3_REGION=us-east-1 \\
    NOTESMCP_S3_ACCESS_KEY_ID=AKIA... \\
    NOTESMCP_S3_SECRET_ACCESS_KEY=your_secret \\
    uv run python scripts/s3_smoke.py

This script:
  1. Resolves a temp cache path.
  2. Opens the adapter.
  3. Pulls everything via sync().
  4. Creates a smoke project (cache-only).
  5. Creates an item under that project with a tag.
  6. Marks the item done.
  7. Marks the item undone.
  8. Archives the item.
  9. Fetches the item and verifies archived=True.
  10. Prints sync_status().

Each step prints what it did. Re-running creates new artifacts each time.

WARNING: This writes a real blob to your S3 bucket. It creates or overwrites
the object at NOTESMCP_S3_KEY (default: notesmcp-smoke.json). Be ready to
clean up the artifact.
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

from notesmcp.adapters.blob import BlobAdapter
from notesmcp.core.ids import new_item_id, new_project_id
from notesmcp.core.models import Item, Project


def _now() -> datetime:
    return datetime.now(UTC)


async def smoke() -> int:
    bucket = os.environ.get("NOTESMCP_S3_BUCKET")
    region = os.environ.get("NOTESMCP_S3_REGION")
    access_key_id = os.environ.get("NOTESMCP_S3_ACCESS_KEY_ID")
    secret_access_key = os.environ.get("NOTESMCP_S3_SECRET_ACCESS_KEY")
    key = os.environ.get("NOTESMCP_S3_KEY", "notesmcp-smoke.json")

    missing = [
        name
        for name, val in [
            ("NOTESMCP_S3_BUCKET", bucket),
            ("NOTESMCP_S3_REGION", region),
            ("NOTESMCP_S3_ACCESS_KEY_ID", access_key_id),
            ("NOTESMCP_S3_SECRET_ACCESS_KEY", secret_access_key),
        ]
        if not val
    ]
    if missing:
        print(f"Missing required env vars: {', '.join(missing)}", file=sys.stderr)
        return 2

    assert bucket is not None and region is not None
    assert access_key_id is not None and secret_access_key is not None

    cache_path = Path(tempfile.mkdtemp(prefix="nsmoke_")) / "cache.db"
    print(f"[1] cache_path = {cache_path}")

    adapter = BlobAdapter.for_store(
        "s3",
        cache_path=cache_path,
        bucket=bucket,
        key=key,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
    )
    await adapter.open()
    try:
        print("[2] adapter open OK")

        print("[3] initial sync...")
        t0 = time.monotonic()
        await adapter.sync()
        print(f"    sync took {time.monotonic() - t0:.2f}s")

        suffix = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")

        print(f"[4] creating project 'smoke-proj-{suffix}' (cache-only)...")
        proj = Project(
            id=new_project_id(),
            name=f"smoke-proj-{suffix}",
            parent_id=None,
            archived=False,
            created_at=_now(),
            updated_at=_now(),
        )
        await adapter.create_project(proj)
        print(f"    project id = {proj.id}")

        print(f"[5] creating item 'smoke {suffix}'...")
        item = Item(
            id=new_item_id(),
            title=f"smoke {suffix}",
            body="Created by s3_smoke.py",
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

        print("[8] archive item...")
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

    print("[DONE] s3 smoke OK")
    return 0


def main() -> None:
    sys.exit(asyncio.run(smoke()))


if __name__ == "__main__":
    main()
