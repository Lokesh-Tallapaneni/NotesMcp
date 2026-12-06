"""Sync a source as soon as it is connected, instead of at the next background interval."""

from __future__ import annotations

from notesmcp.hooks.contract import HookContext, SourceChanged, on_source


@on_source(name="sync_on_connect", connected=True, default_enabled=True)
async def sync_on_connect(event: SourceChanged, ctx: HookContext) -> None:
    if not ctx.sync_soon(event.source):
        ctx.logger.debug("sync_on_connect_no_background_sync", extra={"source": event.source})
