"""Tell open pages and phones which items a sync newly assigned to me."""

from __future__ import annotations

from notesmcp.hooks.contract import HookContext, SyncFinished, on_sync


@on_sync(
    name="assigned_delta",
    when=lambda e: e.outcome == "ok" and bool(e.changes.assigned),
    order=10,
    default_enabled=True,
)
async def assigned_delta(event: SyncFinished, ctx: HookContext) -> None:
    rows = await ctx.get_items(list(event.changes.assigned))
    added = sorted(str(r["external_id"]) for r in rows if r.get("external_id"))
    if added:
        await ctx.publish({"type": "assigned_delta", "source": event.source, "added": added})
