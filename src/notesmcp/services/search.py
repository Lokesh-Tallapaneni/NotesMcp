"""Search helpers: spelling suggestions and which sources a search could see."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from notesmcp.aggregator import AggregatorService
from notesmcp.services.sources import source_state
from notesmcp.services.types import WriteService

_VOCABULARY_ROWS = 2000
_WORD = re.compile(r"[^\W_]{4,}")


@dataclass(frozen=True, slots=True)
class SearchedSource:
    """One source covered by a search."""

    name: str
    state: str  # ok | stale | failing
    last_sync_age_secs: int | None


async def did_you_mean(
    svc: WriteService, text: str, source: str | None
) -> tuple[str | None, int | None]:
    """A close spelling of a single misspelled word, if it finds results; else (None, None)."""
    words = [w for w in text.split() if ":" not in w and not w.startswith("#") and len(w) >= 4]
    if len(words) != 1 or not isinstance(svc, AggregatorService):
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


async def searched_sources(svc: WriteService, only: str | None) -> list[SearchedSource]:
    """Which sources the index covers and how fresh each one is (aggregator mode only)."""
    if not isinstance(svc, AggregatorService):
        return []
    out: list[SearchedSource] = []
    for card in await svc.list_sources(with_counts=False):
        if card.unconfigured or (only is not None and card.name != only):
            continue
        state = source_state(card.health)
        out.append(
            SearchedSource(
                name=str(card.name), state=state, last_sync_age_secs=card.last_sync_age_secs
            )
        )
    return out
