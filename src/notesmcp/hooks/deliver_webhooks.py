"""Send outbound webhooks: queue new change-log events, deliver the due ones, prune the log."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every

# Also run early when items change (``AggregatorService`` wakes it by this name).
JOB_NAME = "deliver_webhooks"


@every(name=JOB_NAME, minutes=1, timeout_secs=120.0, default_enabled=True)
async def deliver_webhooks(ctx: JobContext) -> None:
    await ctx.deliver_webhooks(ctx.now)
    await ctx.maintenance.prune_webhook_attempts(ctx.now)
