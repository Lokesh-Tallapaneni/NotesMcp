"""Whether an agent may still read what an automation's run is about."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.security import api_keys

if TYPE_CHECKING:
    from notesmcp.cache import UnifiedCache
    from notesmcp.cache.automation_agents import StoredAgentRun

__all__ = ["may_read_run"]


async def may_read_run(cache: UnifiedCache, run: StoredAgentRun) -> bool:
    """Checked when the run starts and again when the agent takes its prompt: the item or record
    may have moved since, and a prompt can wait hours for a free slot."""
    fence = await api_keys.key_fence(cache, run.agent_prefix)
    if fence is None:
        return True
    row: dict[str, Any] | None = None
    if run.item_id is not None:
        row = await cache.get_item_row(run.item_id)
    elif run.deleted_record_type is not None:
        row = await cache.records.get_record_type(run.deleted_record_type)
    elif run.record_id is not None:
        row = await cache.records.get_record(run.record_id)
    return row is not None and fence.can_read(row["project_id"])
