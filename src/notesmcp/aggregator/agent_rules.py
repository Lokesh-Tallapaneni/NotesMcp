"""The owner's switches for what agents (agent-kind API keys) may change, and who may review."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from notesmcp.core.errors import HeldByRuleError, ReviewNotAllowedError
from notesmcp.security.scope import current_actor, current_request_id, is_agent

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache

HOLD_SYNCED_EDITS = "hold_synced_edits"
HOLD_DELETES = "hold_deletes"
AGENTS_CREATE_NOTES = "agents_create_notes"
ACCEPT_AGENT_CHANGES = "accept_agent_changes"
# Operations the "hold deletes and archives" rule covers.
DELETE_OPS = frozenset(
    {
        "archive_item",
        "delete_tag",
        "archive_project",
        "archive_record",
        "delete_record",
        "archive_record_type",
    }
)

# rule -> (default, what it does when it holds)
RULES: dict[str, tuple[bool, str]] = {
    HOLD_SYNCED_EDITS: (True, "Hold agent edits to synced items"),
    HOLD_DELETES: (False, "Hold deletes and archives by agents"),
    AGENTS_CREATE_NOTES: (True, "Let agents create local notes freely"),
    ACCEPT_AGENT_CHANGES: (False, "Keep agent changes without review"),
}


def ensure_may_review(change: dict[str, Any]) -> None:
    """Refuse a review of an agent's change by its author, or by an agent key without admin."""
    actor = current_actor()
    if not change["by_agent"] or actor is None or not is_agent(actor):
        return
    if actor.prefix == change["actor_prefix"]:
        raise ReviewNotAllowedError("an agent can't review its own changes")
    if actor.scope != "admin":
        raise ReviewNotAllowedError(
            "an agent's changes are reviewed by you, a person key or an admin key"
        )


def ensure_may_set_rules() -> None:
    """The rules govern agents, so only a person sets them: an agent key, even an admin one,
    could otherwise lift a hold or let its own changes skip review."""
    if is_agent(current_actor()):
        raise ReviewNotAllowedError("an agent can't change the agent rules; you set them")


async def accepts_agent_changes(cache: UnifiedCache) -> bool:
    """Whether the owner keeps agents' changes without review (the rule is off by default)."""
    return (await rule_values(cache))[ACCEPT_AGENT_CHANGES]


def ensure_may_bulk_review() -> None:
    """Accepting every pending change at once is for people, never for an agent key."""
    if is_agent(current_actor()):
        raise ReviewNotAllowedError(
            "an agent can't accept changes in bulk; review them one by one instead"
        )


async def rule_values(cache: UnifiedCache) -> dict[str, bool]:
    """Every rule's current value, with defaults for the ones never set."""
    stored = await cache.agents.get_agent_rules()
    return {name: stored.get(name, default) for name, (default, _) in RULES.items()}


async def guard(cache: UnifiedCache, op: str, *, item_id: str, synced: bool, is_note: bool) -> None:
    """Refuse an agent's change when a rule says to; people are never held."""
    actor = current_actor()
    if actor is None or not is_agent(actor):
        return
    rules = await rule_values(cache)
    broken: str | None = None
    if op == "add_item" and is_note and not rules[AGENTS_CREATE_NOTES]:
        broken = AGENTS_CREATE_NOTES
    elif op in DELETE_OPS and rules[HOLD_DELETES]:
        broken = HOLD_DELETES
    elif synced and op != "add_item" and op not in DELETE_OPS and rules[HOLD_SYNCED_EDITS]:
        broken = HOLD_SYNCED_EDITS
    if broken is None:
        return
    await cache.record_refusal(
        item_id=item_id,
        op=op,
        needed="rule",
        actor_prefix=actor.prefix,
        actor_label=actor.label,
        by_agent=is_agent(actor),
        request_id=current_request_id(),
        require_item=False,
    )
    raise HeldByRuleError(
        broken,
        f"held by your rule: {RULES[broken][1]}. Make this change yourself or switch the rule off.",
    )
