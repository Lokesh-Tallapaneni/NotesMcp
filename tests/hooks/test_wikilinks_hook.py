"""The wikilinks sync hook stores links only where a body can hold one (PERF-206)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any, cast

from notesmcp.core.sync_changes import SyncChanges
from notesmcp.hooks.contract import HookContext, SyncFinished
from notesmcp.hooks.wikilinks import wikilinks


async def test_new_items_without_a_link_are_skipped_and_edited_ones_are_not() -> None:
    bodies = {
        "new-plain": "just text",
        "new-linked": "see [[Plan]]",
        "edited-plain": "the link was removed",
    }
    refreshed: list[str] = []

    async def get_items(ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, "body": bodies[i]} for i in ids]

    async def refresh_wikilinks(item_id: str, body: str) -> None:
        refreshed.append(item_id)

    ctx = cast(
        HookContext, SimpleNamespace(get_items=get_items, refresh_wikilinks=refresh_wikilinks)
    )
    changes = SyncChanges(
        created=("new-plain", "new-linked"),
        updated=("edited-plain",),
        diffs={"edited-plain": {"body": ["see [[Plan]]", "the link was removed"]}},
    )
    await wikilinks.run(SyncFinished("notion", "ok", changes, datetime.now(UTC)), ctx)
    assert refreshed == ["new-linked", "edited-plain"]
