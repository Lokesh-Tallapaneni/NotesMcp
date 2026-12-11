"""LinkType validation at the cache boundary.

Complements `test_item_links.py`. These tests pin down the StrEnum contract:
- Every LinkType member persists as its string value.
- Bypassing the StrEnum and writing a raw, unknown string fails the enum
  coercion path that callers in `operations/links.py` and
  `aggregator/service.py` rely on.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.core.errors import ValidationError
from notesmcp.core.models import LinkType
from tests.databases import make_cache


async def _seed_item(cache: UnifiedCache, *, id: str) -> None:
    await cache.upsert_item(
        id=id,
        source="local",
        external_id=None,
        title=f"t-{id}",
        body="",
        is_task=False,
        done=False,
        assigned_to_me=False,
    )


@pytest.fixture
async def cache(tmp_path):
    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    yield c
    await c.close()


@pytest.mark.parametrize("member", list(LinkType))
@pytest.mark.asyncio
async def test_add_link_accepts_every_link_type_member(
    cache: UnifiedCache, member: LinkType
) -> None:
    await _seed_item(cache, id="A")
    await _seed_item(cache, id="B")
    await cache.add_link(from_item_id="A", to_item_id="B", link_type=member, now=datetime.now(UTC))
    outgoing = await cache.list_links_from("A")
    assert outgoing[0]["link_type"] == member.value


def test_link_type_coercion_rejects_unknown_string() -> None:
    """Mirror the coercion path used by operations/links and aggregator/service.

    The cache layer's signature is `LinkType` — callers coerce a raw wire
    string via `LinkType(value)` before crossing the boundary. An unknown
    string must raise so it never reaches SQL.
    """
    with pytest.raises(ValueError):
        LinkType("not_a_real_kind")


@pytest.mark.asyncio
async def test_aggregator_service_layer_raises_validation_error_on_unknown(
    tmp_path,
) -> None:
    """The aggregator layer wraps the enum miss in ValidationError."""
    from notesmcp.aggregator.build import build_sources
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.config import Settings
    from notesmcp.credentials.store import CredentialStore

    c = make_cache(str(tmp_path / "u.db"))
    await c.open()
    await c.migrate()
    try:
        settings = Settings()
        store = CredentialStore(cache=c, master_key=None)
        sources = await build_sources(
            names=["local"], cache=c, settings=settings, credential_store=store
        )
        svc = AggregatorService(cache=c, sources=sources, settings=settings, credential_store=store)
        a = await svc.add_item(title="A")
        b = await svc.add_item(title="B")
        with pytest.raises(ValidationError):
            await svc.link_items(from_item_id=str(a.id), to_item_id=str(b.id), link_type="bogus")
    finally:
        await c.close()
