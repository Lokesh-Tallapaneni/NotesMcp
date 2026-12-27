"""Send automations: queue what each enabled one matched in the change log, send the due runs."""

from __future__ import annotations

from notesmcp.hooks.contract import JobContext, every

# Also run early when items change (``AggregatorService`` wakes it by this name).
JOB_NAME = "deliver_automations"


@every(name=JOB_NAME, minutes=1, timeout_secs=120.0, default_enabled=True)
async def deliver_automations(ctx: JobContext) -> None:
    await ctx.deliver_automations(ctx.now)
    await ctx.maintenance.prune_automation_runs(ctx.now)
    await ctx.maintenance.prune_agent_runs(ctx.now)
