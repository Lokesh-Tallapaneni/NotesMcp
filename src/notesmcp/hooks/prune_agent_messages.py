"""Drop agent messages past their retention; sending no longer prunes."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="prune_agent_messages", hours=1, default_enabled=True)
async def prune_agent_messages(ctx: JobContext) -> None:
    await ctx.maintenance.prune_agent_messages(ctx.now)
