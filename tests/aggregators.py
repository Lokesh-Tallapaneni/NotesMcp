"""An aggregator over a test's own cache, for services that take ``agg`` where the test builds only
a cache (the agent services take ``agg``, never the bare cache)."""

from __future__ import annotations

import weakref

from notesmcp.aggregator.service import AggregatorService
from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.credentials.store import CredentialStore

_over: weakref.WeakKeyDictionary[UnifiedCache, AggregatorService] = weakref.WeakKeyDictionary()


def agg_for(cache: UnifiedCache) -> AggregatorService:
    """The one aggregator over ``cache`` (built on first use), with no sources.

    It keeps the cache's clock, so a test that set ``cache.agents.clock`` keeps its time.
    """
    found = _over.get(cache)
    if found is None:
        found = AggregatorService(
            cache=cache,
            sources={},
            settings=Settings(),
            credential_store=CredentialStore(cache=cache, master_key=None),
            clock=cache.agents.clock,
        )
        _over[cache] = found
    return found
