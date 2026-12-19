"""Search helpers: spelling suggestions and which sources a search could see."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from notesmcp.aggregator import AggregatorService
from notesmcp.core.models import ItemQuery

_VOCABULARY_ROWS = 2000
_WORD = re.compile(r"[^\W_]{4,}")


@dataclass(frozen=True, slots=True)
class SearchedSource:
    """One source covered by a search."""

    name: str
    state: str  # ok | stale | failing
    last_sync_age_secs: int | None


async def did_you_mean(
    svc: AggregatorService, text: str, source: str | None
) -> tuple[str | None, int | None]:
    """A close spelling of a single misspelled word, if it finds results; else (None, None)."""
    words = [w for w in text.split() if ":" not in w and not w.startswith("#") and len(w) >= 4]
    if len(words) != 1:
        return None, None
    # A word that finds items is spelled right; the empty result came from the rest of the query.
    # When the query is only that word, the caller has just searched it and found nothing.
    if text.strip() != words[0] and await svc.search(words[0], limit=1, source=source):
        return None, None
    titles = await svc.cache.list_item_titles(limit=_VOCABULARY_ROWS)
    vocabulary = {w.lower() for title in titles for w in _WORD.findall(title)}
    for candidate in difflib.get_close_matches(
        words[0].lower(), sorted(vocabulary), n=3, cutoff=0.75
    ):
        if candidate == words[0].lower():
            continue
        hits = await svc.search(candidate, limit=50, source=source)
        if hits:
            return candidate, len(hits)
    return None, None


# An empty result only needs to say hidden matches exist, and roughly how many.
HIDDEN_MATCHES_MAX = 100


async def hidden_matches(svc: AggregatorService, text: str, source: str | None) -> int | None:
    """How many items match but are hidden from every list (archived, in an archived project or
    snoozed), up to :data:`HIDDEN_MATCHES_MAX`; None when there are none. Asked only when the
    search found nothing, so every match it counts is a hidden one."""
    every = ItemQuery(include_archived=True, include_snoozed=True)
    found = await svc.search(text, limit=HIDDEN_MATCHES_MAX, source=source, filters=every)
    return len(found) or None


async def searched_sources(svc: AggregatorService, only: str | None) -> list[SearchedSource]:
    """Which sources the index covers and how fresh each one is."""
    out: list[SearchedSource] = []
    for card in await svc.list_sources(with_counts=False):
        if card.unconfigured or (only is not None and card.name != only):
            continue
        out.append(
            SearchedSource(
                name=str(card.name), state=card.state, last_sync_age_secs=card.last_sync_age_secs
            )
        )
    return out
