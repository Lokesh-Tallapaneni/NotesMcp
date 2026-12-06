"""Log what a sync changed, so History shows "Changed in Todoist" beside local edits."""

from __future__ import annotations

from notesmcp.hooks.contract import HookContext, SyncFinished, on_sync


@on_sync(
    name="upstream_history",
    when=lambda e: e.outcome in {"ok", "partial"} and bool(e.changes.created or e.changes.updated),
    order=20,
    timeout_secs=30.0,
    default_enabled=True,
)
async def upstream_history(event: SyncFinished, ctx: HookContext) -> None:
    changes = event.changes
    for row in await ctx.get_items(list(changes.created)):
        diff = {"__created__": [None, str(row["title"])]}
        await ctx.record_upstream_change(str(row["id"]), event.source, diff)
    for item_id in changes.updated:
        diff = {name: [before, after] for name, (before, after) in changes.diffs[item_id].items()}
        await ctx.record_upstream_change(item_id, event.source, diff)
