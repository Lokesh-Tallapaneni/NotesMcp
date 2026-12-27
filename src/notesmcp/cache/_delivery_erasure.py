"""Erasing a record's values from what still carries them: automation runs, agent runs and
webhook deliveries."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from notesmcp.cache._automation_agent_steps import UNSTARTED

if TYPE_CHECKING:
    from notesmcp.storage.contract import Database

# Where each kind of delivery names its record.
RECORD_TABLES: Final = (
    "automation_run_records",
    "automation_agent_runs",
    "webhook_attempt_records",
)
_VALUES_DELETED: Final = "Not sent: a field's values were deleted while this waited."
_BLANK_RUN: Final = "title = '(a record)', prompt = '', about = ''"


async def blank_finished(db: Database, record_ids: str, param: str) -> None:
    """Drop the values from what is finished, and from agent runs already started (their agent
    was told). ``record_ids`` is the SQL naming the records, with one parameter."""
    await db.execute(
        f"UPDATE automation_agent_runs SET {_BLANK_RUN} "
        f"WHERE NOT ({UNSTARTED}) AND record_id IN ({record_ids})",
        (param,),
    )
    await db.execute(
        "UPDATE automation_runs SET request = '{}', response_excerpt = NULL, failure = NULL "
        "WHERE status <> 'pending' AND id IN "
        f"(SELECT run_id FROM automation_run_records WHERE record_id IN ({record_ids}))",
        (param,),
    )
    await db.execute(
        "UPDATE webhook_attempts SET payload = '{}', response_excerpt = NULL "
        "WHERE status <> 'pending' AND id IN "
        f"(SELECT attempt_id FROM webhook_attempt_records WHERE record_id IN ({record_ids}))",
        (param,),
    )


async def fail_waiting(db: Database, record_ids: str, param: str, *, deleted: str, at: str) -> None:
    """End what still waits for these records, or for the ones already deleted (``deleted``),
    saying why. ``attempt`` moves so that a send under way cannot store its answer over this."""
    of_them = f"record_id = ? OR record_id IN ({record_ids})"
    await db.execute(
        "UPDATE automation_runs SET status = 'failed', request = '{}', "
        "response_excerpt = NULL, failure = ?, attempt = attempt + 1, at = ?, next_at = ? "
        "WHERE status = 'pending' AND id IN "
        f"(SELECT run_id FROM automation_run_records WHERE {of_them})",
        (_VALUES_DELETED, at, at, deleted, param),
    )
    await db.execute(
        f"UPDATE automation_agent_runs SET status = 'failed', {_BLANK_RUN}, "
        f"reason = 'a field''s values were deleted', ended_at = ? WHERE {UNSTARTED} "
        f"AND ({of_them})",
        (at, deleted, param),
    )
    await db.execute(
        "UPDATE webhook_attempts SET status = 'failed', payload = '{}', "
        "response_excerpt = ?, attempt = attempt + 1, at = ?, next_at = ? "
        "WHERE status = 'pending' AND id IN "
        f"(SELECT attempt_id FROM webhook_attempt_records WHERE {of_them})",
        (_VALUES_DELETED, at, at, deleted, param),
    )


__all__ = ["RECORD_TABLES", "blank_finished", "fail_waiting"]
