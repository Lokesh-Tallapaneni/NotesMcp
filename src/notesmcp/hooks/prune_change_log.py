"""Drop change-log entries (items and record events) older than 90 days."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="prune_change_log", hours=1, default_enabled=True)
async def prune_change_log(ctx: JobContext) -> None:
    await ctx.maintenance.prune_change_log(ctx.now)
