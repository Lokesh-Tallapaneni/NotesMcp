"""Look for an app update once a day (packaged builds only; nothing happens from source)."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every


# Every 15 minutes so a headless server meets its install hour; the check itself is daily.
@every(name="check_updates", minutes=15, timeout_secs=1800.0, default_enabled=True)
async def check_updates(ctx: JobContext) -> None:
    await ctx.check_updates(ctx.now)
