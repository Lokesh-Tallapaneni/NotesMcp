"""Drop idempotency keys past their TTL; lookups already ignore them."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="purge_idempotency_keys", hours=1, default_enabled=True)
async def purge_idempotency_keys(ctx: JobContext) -> None:
    await ctx.maintenance.purge_idempotency_keys(ctx.now)
