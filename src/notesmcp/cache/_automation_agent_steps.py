"""Steps other cache writes take on the agent side of automations: whom an automation asks, and
the runs left behind when it is turned off."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from notesmcp.cache._automation_rows import StoredAutomation

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

TURNED_OFF: Final[str] = "the automation was turned off"
_CHANGED: Final[str] = "the automation was changed"
UNSTARTED: Final[str] = "status IN ('waiting', 'queued')"


async def save_agent_action(
    db: Database, automation: StoredAutomation, before: StoredAutomation | None
) -> None:
    """Store whom it asks (or that it sends a message). Runs not started yet were asked of the
    agent they name, so they are skipped once it asks another or is off."""
    agent = automation.agent
    if agent is None:
        await db.execute("DELETE FROM automation_agents WHERE automation_id = ?", (automation.id,))
    else:
        await db.execute(
            "INSERT INTO automation_agents "
            "(automation_id, agent_id, agent_name, start_mode, chat_mode, per_hour) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (automation_id) DO UPDATE SET "
            "agent_id = excluded.agent_id, agent_name = excluded.agent_name, "
            "start_mode = excluded.start_mode, chat_mode = excluded.chat_mode, "
            "per_hour = excluded.per_hour",
            (automation.id, agent.agent_id, agent.agent_name, agent.start, agent.chat,
             agent.per_hour),
        )  # fmt: skip
    if before is None or before.agent is None:
        return
    if agent is None or agent.agent_id != before.agent.agent_id:
        await skip_unstarted(db, automation.id, _CHANGED, at=automation.updated_at)
    elif not automation.enabled:
        await skip_unstarted(db, automation.id, TURNED_OFF, at=automation.updated_at)


async def skip_unstarted(db: Database, automation_id: str, reason: str, *, at: str) -> None:
    await db.execute(
        "UPDATE automation_agent_runs SET status = 'skipped', reason = ?, ended_at = ? "
        f"WHERE automation_id = ? AND {UNSTARTED}",
        (reason, at, automation_id),
    )


__all__ = [
    "TURNED_OFF",
    "UNSTARTED",
    "save_agent_action",
    "skip_unstarted",
]
