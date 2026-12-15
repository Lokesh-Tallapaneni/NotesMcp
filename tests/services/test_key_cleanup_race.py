"""A new key for a tool revokes its never-used keys, unless one gets used meanwhile."""

from __future__ import annotations

from notesmcp.security import api_keys as ak
from notesmcp.services import api_keys as key_service
from tests.web.conftest import _build_aggregator

LABEL = "Cursor (connected from Settings)"


async def test_a_key_first_used_while_the_new_one_is_made_keeps_working() -> None:
    agg = await _build_aggregator()
    try:
        old = await ak.mint(agg.cache, label=LABEL, scope="write", kind="agent")

        async def make() -> ak.MintedKey:
            # The old client connects for the first time while the new key is being made.
            assert await ak.verify(agg.cache, token=old.token) is not None
            return await ak.mint(agg.cache, label=LABEL, scope="write", kind="agent")

        new = await key_service.new_key_for_label(agg, label=LABEL, make=make)
        ak.clear_verify_cache(agg.cache)
        assert await ak.verify(agg.cache, token=old.token) is not None
        assert await ak.verify(agg.cache, token=new.token) is not None
    finally:
        await agg.cache.close()


async def test_a_key_still_unused_is_revoked() -> None:
    agg = await _build_aggregator()
    try:
        old = await ak.mint(agg.cache, label=LABEL, scope="write", kind="agent")

        async def make() -> ak.MintedKey:
            return await ak.mint(agg.cache, label=LABEL, scope="write", kind="agent")

        await key_service.new_key_for_label(agg, label=LABEL, make=make)
        assert await ak.verify(agg.cache, token=old.token) is None
    finally:
        await agg.cache.close()
