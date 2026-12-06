"""Delete archived items whose time in the archive is up."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


@every(name="purge_archived", minutes=10, default_enabled=True)
async def purge_archived(ctx: JobContext) -> None:
    purged = await ctx.maintenance.purge_archived(ctx.now)
    if purged:
        ctx.logger.info("archive_purged", extra={"items": purged})
