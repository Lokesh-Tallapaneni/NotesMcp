"""The web palette pages are drawn in, chosen in Settings and kept on the server."""

from __future__ import annotations

import logging

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError

logger = logging.getLogger(__name__)

PALETTES = ("graphite", "paper", "console")
DEFAULT_PALETTE = "graphite"
_KEY = "palette"


async def get_palette(agg: AggregatorService) -> dict[str, str]:
    """The saved palette; the default when none is saved."""
    stored = await agg.cache.get_app_setting(_KEY)
    if stored is None:
        return {"palette": DEFAULT_PALETTE}
    if stored not in PALETTES:
        # A palette removed in a later release: pages fall back to the default until one is chosen.
        logger.warning("unknown saved palette", extra={"palette": stored})
        return {"palette": DEFAULT_PALETTE}
    return {"palette": stored}


async def set_palette(agg: AggregatorService, palette: object) -> dict[str, str]:
    """Save one of ``PALETTES``; anything else is refused."""
    if not isinstance(palette, str) or palette not in PALETTES:
        raise ValidationError(field="palette", reason=f"must be one of {', '.join(PALETTES)}")
    await agg.cache.set_app_setting(_KEY, palette)
    return {"palette": palette}


# The phone bar: up to four of these, in this (the Menu's) order; Menu always follows them.
PHONE_TABS = (
    "today",
    "inbox",
    "review",
    "tasks",
    "notes",
    "upcoming",
    "projects",
    "records",
    "tree",
    "map",
    "insights",
    "tags",
    "activity",
    "agents",
    "sources",
    "archive",
)
DEFAULT_PHONE_TABS = ("today", "inbox", "tasks", "notes")
MAX_PHONE_TABS = 4
_TABS_KEY = "phone_tabs"


def _in_menu_order(tabs: list[str]) -> list[str]:
    return [tab for tab in PHONE_TABS if tab in tabs]


async def get_phone_tabs(agg: AggregatorService) -> dict[str, list[str]]:
    """The saved phone bar; the default when none is saved or a saved tab was since removed."""
    stored = await agg.cache.get_app_setting(_TABS_KEY)
    tabs = stored.split(",") if stored else []
    if not tabs or any(tab not in PHONE_TABS for tab in tabs):
        if stored:
            logger.warning("unknown saved phone tabs", extra={"phone_tabs": stored})
        return {"tabs": list(DEFAULT_PHONE_TABS)}
    return {"tabs": _in_menu_order(tabs)}


async def set_phone_tabs(agg: AggregatorService, tabs: object) -> dict[str, list[str]]:
    """Save one to four distinct ``PHONE_TABS``; they are kept in the Menu's order."""
    if (
        not isinstance(tabs, list)
        or not 1 <= len(tabs) <= MAX_PHONE_TABS
        or len(set(tabs)) != len(tabs)
        or any(tab not in PHONE_TABS for tab in tabs)
    ):
        raise ValidationError(
            field="tabs",
            reason=f"pick one to {MAX_PHONE_TABS} different tabs from {', '.join(PHONE_TABS)}",
        )
    ordered = _in_menu_order(tabs)
    await agg.cache.set_app_setting(_TABS_KEY, ",".join(ordered))
    return {"tabs": ordered}
