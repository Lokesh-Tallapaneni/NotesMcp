"""Repeat rules for local tasks (kept on this server, with the follow-up made on completion)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol, cast

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.core.ids import as_item_id
from notesmcp.core.recurrence import Rule, parse_rule
from notesmcp.registry import Capability, lookup
from notesmcp.services._shared import require_item

CLEAR = "none"
LOCAL = "local"


class RepeatOwner(Protocol):
    """A provider that keeps repeats itself (declares ``Capability.SET_REPEAT``)."""

    @staticmethod
    def format_repeat(rule: Rule) -> str: ...

    @staticmethod
    def repeat_label(payload: Mapping[str, Any]) -> str | None: ...


def repeat_owner(source: str) -> RepeatOwner | None:
    """The provider class that keeps ``source``'s repeats, or None when this server keeps them."""
    if not lookup.is_registered(source) or Capability.SET_REPEAT not in lookup.capabilities(source):
        return None
    return cast(RepeatOwner, lookup.load_source_class(source))


def remote_repeat(source: str, payload: Mapping[str, Any]) -> dict[str, Any] | None:
    """The repeat a provider reports for one of its tasks, shown read-only."""
    owner = repeat_owner(source)
    label = owner.repeat_label(payload) if owner is not None else None
    return {"rule": None, "label": label, "managed_by": source} if label else None


def _where_repeats_work() -> str:
    names = [LOCAL] + [s.title for s in lookup.specs() if Capability.SET_REPEAT in s.capabilities]
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


async def check_recurrence(
    agg: AggregatorService, item_id: str, text: str, *, is_task: bool | None = None
) -> dict[str, Any]:
    """The item row when it can repeat as ``text`` says, else the reason it cannot.

    ``is_task`` is what the item will be once the same edit is applied.
    """
    row = await require_item(agg, item_id)
    if not (bool(row["is_task"]) if is_task is None else is_task):
        raise ValidationError(field="repeat", reason="only tasks can repeat; this item is a note")
    if row["source"] != LOCAL and repeat_owner(row["source"]) is None:
        raise ValidationError(
            field="repeat",
            reason=(
                f"repeating is available for {_where_repeats_work()} tasks; "
                f"this one lives in {row['source']}"
            ),
        )
    if text.strip().lower() != CLEAR:
        parse_rule(text)
    return row


async def set_recurrence(agg: AggregatorService, item_id: str, text: str) -> dict[str, Any]:
    """Make a local task repeat (``none`` stops it) and return what is now stored."""
    row = await check_recurrence(agg, item_id, text)
    owner = repeat_owner(row["source"])
    if owner is not None:
        return await _set_at_source(agg, item_id, text, row["source"], owner)
    if text.strip().lower() == CLEAR:
        await agg.set_repeat(item_id, None)
        return {"repeat": None}
    rule = parse_rule(text)
    await agg.set_repeat(item_id, rule.key())
    return {"repeat": {"rule": rule.key(), "label": rule.label()}}


async def _set_at_source(
    agg: AggregatorService, item_id: str, text: str, source: str, owner: RepeatOwner
) -> dict[str, Any]:
    """The provider keeps the repeat itself: send it there and report what it will now do."""
    if text.strip().lower() == CLEAR:
        await agg.set_remote_repeat(as_item_id(item_id), None)
        return {"repeat": None}
    phrase = owner.format_repeat(parse_rule(text))
    await agg.set_remote_repeat(as_item_id(item_id), phrase)
    return {"repeat": {"rule": None, "label": phrase, "managed_by": source}}
