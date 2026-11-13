"""The owner's switches for what agents (API-key callers) may change."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.core.errors import HeldByRuleError, ReviewNotAllowedError
from notesmcp.security.scope import current_actor, current_request_id

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

HOLD_SYNCED_EDITS = "hold_synced_edits"
HOLD_DELETES = "hold_deletes"
AGENTS_CREATE_NOTES = "agents_create_notes"

# rule -> (default, what it does when it holds)
RULES: dict[str, tuple[bool, str]] = {
    HOLD_SYNCED_EDITS: (False, "Hold agent edits to synced items"),
    HOLD_DELETES: (False, "Hold deletes and archives by agents"),
    AGENTS_CREATE_NOTES: (True, "Let agents create local notes freely"),
}
_HUMANS = ("local", "system")


def is_agent() -> bool:
    actor = current_actor()
    return actor is not None and actor.prefix not in _HUMANS


def ensure_may_review(change: dict[str, Any]) -> None:
    """Refuse a review of an agent's change by its author, or by an agent key without admin."""
    if change["actor_prefix"] in _HUMANS or not is_agent():
        return
    actor = current_actor()
    assert actor is not None
    if actor.prefix == change["actor_prefix"]:
        raise ReviewNotAllowedError("an agent can't review its own changes")
    if actor.scope != "admin":
        raise ReviewNotAllowedError(
            "an agent's changes are reviewed by you, a person key or an admin key"
        )


def ensure_may_bulk_review() -> None:
    """Accepting every pending change at once is for people, never for an agent key."""
    if is_agent():
        raise ReviewNotAllowedError(
            "an agent can't accept changes in bulk; review them one by one instead"
        )


async def rule_values(cache: UnifiedCache) -> dict[str, bool]:
    """Every rule's current value, with defaults for the ones never set."""
    stored = await cache.get_agent_rules()
    return {name: stored.get(name, default) for name, (default, _) in RULES.items()}


async def guard(cache: UnifiedCache, op: str, *, item_id: str, synced: bool, is_note: bool) -> None:
    """Refuse an agent's change when a rule says to; humans are never held."""
    if not is_agent():
        return
    rules = await rule_values(cache)
    broken: str | None = None
    if op == "add_item" and is_note and not rules[AGENTS_CREATE_NOTES]:
        broken = AGENTS_CREATE_NOTES
    elif op == "archive_item" and rules[HOLD_DELETES]:
        broken = HOLD_DELETES
    elif synced and op not in {"add_item", "archive_item"} and rules[HOLD_SYNCED_EDITS]:
        broken = HOLD_SYNCED_EDITS
    if broken is None:
        return
    actor = current_actor()
    assert actor is not None
    await cache.record_item_change(
        item_id=item_id,
        op=f"refused:{op}:rule",
        actor_prefix=actor.prefix,
        actor_label=actor.label,
        request_id=current_request_id(),
    )
    raise HeldByRuleError(
        broken,
        f"held by your rule: {RULES[broken][1]}. Make this change yourself or switch the rule off.",
    )
