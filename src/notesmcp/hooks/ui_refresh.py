"""Refresh open pages and phones once after a sync changed items."""

from __future__ import annotations

from notesmcp.hooks.contract import HookContext, SyncFinished, on_sync


@on_sync(
    name="ui_refresh",
    when=lambda e: e.outcome in {"ok", "partial"} and bool(e.changes),
    order=90,
    default_enabled=True,
)
async def ui_refresh(event: SyncFinished, ctx: HookContext) -> None:
    await ctx.publish(
        {
            "type": "item_changed",
            "op": "sync",
            "source": event.source,
            "item_ids": list(event.changes.touched),
        }
    )
