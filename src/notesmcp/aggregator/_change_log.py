"""The item change log: which writes are logged, and the before/after state each one diffs."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from notesmcp.aggregator.agent_rules import accepts_agent_changes
from notesmcp.cache import StoredComment
from notesmcp.core.sync_changes import DIFF_FIELDS
from notesmcp.security.scope import (
    ScopeError,
    current_actor,
    current_request_id,
    is_agent,
)

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


class _CacheOwner(Protocol):
    @property
    def _cache(self) -> UnifiedCache: ...


# Item operations whose first argument is the item id unless noted in _ITEM_ARG.
_LOGGED_OPS = frozenset(
    {
        "add_item",
        "update_item",
        "set_body",
        "archive_item",
        "restore_item",
        "unsnooze",
        "mark_done",
        "mark_undone",
        "snooze",
        "set_due",
        "add_comment",
        "set_assignee",
        "set_remote_status",
        "add_remote_label",
        "remove_remote_label",
        "set_remote_repeat",
        "set_project",
        "add_tags",
        "remove_tags",
        "add_dependency",
        "remove_dependency",
        "set_parent",
        "link_items",
        "unlink_items",
        "pin_item",
        "unpin_item",
        "set_priority",
        "set_plan",
        "set_repeat",
        "import_remote",
    }
)
# Writes that create the item they log: its id is the result, and there is nothing before.
_CREATES = frozenset({"add_item", "import_remote"})
_ITEM_ARG = {
    "add_dependency": ("blocked_id", 1),
    "remove_dependency": ("blocked_id", 1),
    "link_items": ("from_item_id", None),
    "unlink_items": ("from_item_id", None),
}


# Item columns whose change a person can accept or revert from the Inbox.
# The fields a change shows and a review reverts, the same ones a sync's diff carries.
_REVIEWED_FIELDS = DIFF_FIELDS
# Settings kept beside an item on this server; an op reads only the one it changes.
OVERLAY_FIELDS = ("pinned", "priority", "plan", "repeat")
_OVERLAY_OF_OP = {
    "pin_item": "pinned",
    "unpin_item": "pinned",
    "set_priority": "priority",
    "set_plan": "plan",
    "set_repeat": "repeat",
}
# Operations that carry no reviewable diff (they touch other tables or the remote only).
_NO_DIFF_OPS = frozenset(
    {
        "add_comment",
        "set_assignee",
        "set_remote_status",
        "add_remote_label",
        "remove_remote_label",
        "set_remote_repeat",
        "add_dependency",
        "remove_dependency",
        "set_parent",
        "link_items",
        "unlink_items",
    }
)


def _logged_item_id(op: str, args: tuple[Any, ...], kwargs: dict[str, Any], result: Any) -> str:
    if op in _CREATES:
        return str(getattr(result, "id", result) or "")
    name, position = _ITEM_ARG.get(op, ("item_id", 0))
    raw = kwargs.get(name)
    if raw is None and position is not None and len(args) > position:
        raw = args[position]
    if raw is None and args and name != "from_item_id":
        raw = args[0]
    return str(raw or "")


def overlays_for(op: str) -> tuple[str, ...]:
    """The overlay field ``op`` changes, if it changes one."""
    field = _OVERLAY_OF_OP.get(op)
    return (field,) if field else ()


async def _overlay_value(cache: UnifiedCache, item_id: str, field: str) -> Any:
    if field == "pinned":
        return item_id in await cache.get_pinned_times_by_ids([item_id])
    if field == "priority":
        return (await cache.get_priorities([item_id])).get(item_id)
    if field == "plan":
        return (await cache.get_plans([item_id])).get(item_id)
    if field == "repeat":
        return (await cache.get_recurrences([item_id])).get(item_id)
    raise ValueError(f"unknown overlay field: {field!r}")


async def _item_state(
    self: _CacheOwner, item_id: str, overlays: tuple[str, ...] = ()
) -> dict[str, Any] | None:
    row = await self._cache.get_item_row(item_id)
    if row is None:
        return None
    state = {
        f: (bool(row[f]) if f in {"is_task", "done", "archived"} else row[f])
        for f in _REVIEWED_FIELDS
    }
    state["tags"] = (await self._cache.get_tag_names_for_items([item_id])).get(item_id, [])
    for field in overlays:
        state[field] = await _overlay_value(self._cache, item_id, field)
    return state


@dataclass(slots=True)
class _PendingDiff:
    """One logged write's item state; the write fills it in under its lock when it gets there."""

    item_id: str
    before: dict[str, Any] | None
    overlays: tuple[str, ...] = ()
    after: dict[str, Any] | None = None
    captured: bool = False
    token: Token[_PendingDiff | None] | None = None


_PENDING_DIFF: ContextVar[_PendingDiff | None] = ContextVar("notesmcp_pending_diff", default=None)
# Set by a write answered from its idempotency key: it changed nothing, so it logs nothing.
_REPLAYED: ContextVar[bool] = ContextVar("notesmcp_replayed_write", default=False)


def mark_replayed() -> None:
    """Note that the running write returned an earlier result for its idempotency key."""
    _REPLAYED.set(True)


async def _snapshot_before(
    self: _CacheOwner, op: str, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> _PendingDiff | None:
    """The item as it was before a logged write, so the change can be diffed and reverted."""
    _REPLAYED.set(False)
    if op not in _LOGGED_OPS or op in _NO_DIFF_OPS or op in _CREATES:
        return None
    item_id = _logged_item_id(op, args, kwargs, None)
    if not item_id:
        return None
    overlays = overlays_for(op)
    pending = _PendingDiff(
        item_id=item_id, before=await _item_state(self, item_id, overlays), overlays=overlays
    )
    pending.token = _PENDING_DIFF.set(pending)
    return pending


async def _record_refusal(
    self: _CacheOwner,
    op: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    refusal: ScopeError,
) -> None:
    """Log that a key was refused an item write, over MCP as well as HTTP."""
    actor = refusal.actor
    if actor is None or op not in _LOGGED_OPS or op in _CREATES:
        return
    item_id = _logged_item_id(op, args, kwargs, None)
    if not item_id:
        return
    refusal.logged = await self._cache.record_refusal(
        item_id=item_id,
        op=op,
        needed=refusal.needed,
        actor_prefix=actor.prefix,
        actor_label=actor.label,
        by_agent=is_agent(actor),
        request_id=current_request_id(),
    )


async def _record_change(
    self: _CacheOwner,
    op: str,
    args: tuple[Any, ...],
    kwargs: dict[str, Any],
    result: Any,
    pending: _PendingDiff | None = None,
) -> None:
    """After a successful item write, log which key made it and what it changed."""
    if pending is not None and pending.token is not None:
        _PENDING_DIFF.reset(pending.token)
    if op not in _LOGGED_OPS or _REPLAYED.get():
        return
    if op in _NO_DIFF_OPS and result is False:
        return  # the write found things already as asked, so nothing changed to log
    item_id = _logged_item_id(op, args, kwargs, result)
    if not item_id:
        return
    diff: dict[str, Any] | None = None
    if op == "add_item":
        diff = {"__created__": [None, str(getattr(result, "title", ""))]}
    elif pending is not None and pending.before is not None:
        before = pending.before
        after = (
            pending.after
            if pending.captured
            else await _item_state(self, item_id, pending.overlays)
        )
        if after is not None:
            diff = {k: [before[k], after[k]] for k in after if before.get(k) != after[k]} or None
        if diff is None:
            return  # nothing a person could review changed, so there is nothing to log
    actor = current_actor()
    by_agent = is_agent(actor)
    await self._cache.record_item_change(
        item_id=item_id,
        op=op,
        actor_prefix=actor.prefix if actor else "system",
        actor_label=actor.label if actor else "system",
        request_id=current_request_id(),
        by_agent=by_agent,
        diff=diff,
        # The owner's rule keeps an agent's change as made: logged as accepted, never queued.
        accepted=by_agent and diff is not None and await accepts_agent_changes(self._cache),
        # A kept comment's own time, which is how an event finds the comment it is about.
        at=result.created_at if isinstance(result, StoredComment) else None,
    )


@asynccontextmanager
async def _logged_write(owner: _CacheOwner, item_id: str) -> AsyncIterator[None]:
    """Read the change log's before and after state inside the caller's write lock."""
    pending = _PENDING_DIFF.get()
    if pending is None or pending.item_id != item_id:
        yield
        return
    if not pending.captured:
        pending.before = await _item_state(owner, item_id, pending.overlays)
    yield
    pending.after = await _item_state(owner, item_id, pending.overlays)
    pending.captured = True
