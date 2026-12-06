"""What a page or client knows about providers: names, short codes, abilities, source states."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, TypedDict

from notesmcp.aggregator.source_card import SOURCE_STATES
from notesmcp.core.models import is_local
from notesmcp.registry import lookup
from notesmcp.registry.spec import VERB_CAPABILITY

# A control on a provider item and the write verb behind it; the write gate refuses the verb
# unless the provider's spec declares its capability, so the control is offered on the same rule.
PROVIDER_FLAGS: Mapping[str, str] = {
    "due": "set_due",
    "assignee": "set_assignee",
    "tags": "add_remote_label",
    "repeat": "set_repeat",
    "comments": "list_comments",
    "add_comment": "add_comment",
    "done": "mark_done",
    "undone": "mark_undone",
}
# Edits the server makes only to local items (title and body edits, project, snooze, archive).
LOCAL_ONLY: tuple[str, ...] = ("title", "body", "move", "snooze", "archive")
CAN_KEYS: tuple[str, ...] = (*LOCAL_ONLY, *PROVIDER_FLAGS)


def item_can(source: str) -> dict[str, bool]:
    """Which controls an item from ``source`` may show; local items: all but provider comments."""
    if is_local(source):
        return {key: key not in ("comments", "add_comment") for key in CAN_KEYS}
    declared = lookup.capabilities(source) if lookup.is_registered(source) else frozenset()
    can = dict.fromkeys(LOCAL_ONLY, False)
    can.update({flag: VERB_CAPABILITY[verb] in declared for flag, verb in PROVIDER_FLAGS.items()})
    return can


class SourceDisplay(TypedDict):
    title: str
    short_code: str
    hide_ref: bool


class SourceCatalog(TypedDict):
    providers: list[dict[str, Any]]
    states: list[str]


def source_display(name: str) -> SourceDisplay:
    """How a client shows the source ``name``; an unregistered name stands for itself."""
    if not lookup.is_registered(name):
        return {"title": name, "short_code": name[:2].upper(), "hide_ref": False}
    spec = lookup.get(name)
    return {
        "title": spec.title,
        "short_code": spec.display.short_code,
        "hide_ref": spec.display.hide_ref,
    }


def source_catalog() -> SourceCatalog:
    """Every registered provider as pages show it, and every state a source can report."""
    return {
        "providers": [
            {
                "name": entry.name,
                "title": entry.title,
                "short_code": entry.short_code,
                "hide_ref": entry.hide_ref,
                "capabilities": list(entry.capabilities),
                "family": lookup.get(entry.name).family,
                "can": item_can(entry.name),
            }
            for entry in lookup.catalog()
        ],
        "states": list(SOURCE_STATES),
    }


def source_catalog_json() -> str:
    """The catalog as compact JSON, for the shell's ``source-catalog`` meta element."""
    return json.dumps(source_catalog(), separators=(",", ":"))


__all__ = [
    "CAN_KEYS",
    "LOCAL_ONLY",
    "PROVIDER_FLAGS",
    "item_can",
    "source_catalog",
    "source_catalog_json",
    "source_display",
]
