"""Refresh the query planner's statistics, so it keeps choosing the indexes as data grows."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="refresh_planner_stats", hours=6, default_enabled=True)
async def refresh_planner_stats(ctx: JobContext) -> None:
    await ctx.maintenance.refresh_planner_stats()
