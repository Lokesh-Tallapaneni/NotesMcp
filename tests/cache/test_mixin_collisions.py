"""No two ``UnifiedCache`` mixins define the same public name (audit P2-5).

The class is assembled from many mixins; a second definition would silently shadow the first
through the MRO. ``SqliteCacheBase`` and ``UnifiedCache`` may override on purpose.
"""

from __future__ import annotations

from collections import defaultdict

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.cache.unified import UnifiedCache

_MAY_OVERRIDE = {UnifiedCache, SqliteCacheBase, object}


def test_no_two_mixins_define_the_same_public_name() -> None:
    owners: dict[str, list[str]] = defaultdict(list)
    for cls in UnifiedCache.__mro__:
        if cls in _MAY_OVERRIDE or cls.__module__.startswith(("typing", "abc")):
            continue
        for name in vars(cls):
            if not name.startswith("_"):
                owners[name].append(cls.__name__)
    assert len(owners) > 100
    assert {n: c for n, c in owners.items() if len(c) > 1} == {}
