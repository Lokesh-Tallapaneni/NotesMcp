"""Drop rejected record writes past their retention or beyond the cap."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="prune_record_failures", hours=1, default_enabled=True)
async def prune_record_failures(ctx: JobContext) -> None:
    await ctx.maintenance.prune_record_failures(ctx.now)
