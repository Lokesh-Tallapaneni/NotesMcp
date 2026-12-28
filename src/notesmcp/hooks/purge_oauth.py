"""Drop expired OAuth codes and tokens, and end connections no token can use any more."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="purge_oauth", hours=1, default_enabled=True)
async def purge_oauth(ctx: JobContext) -> None:
    await ctx.maintenance.purge_oauth(ctx.now)
