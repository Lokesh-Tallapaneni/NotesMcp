import asyncio

from notesmcp.adapters.postgres.adapter import PostgresAdapter


async def test_concurrent_get_or_create_tag_same_name(adapter: PostgresAdapter) -> None:
    """Three concurrent get_or_create_tag('racey') calls produce one tag."""
    results = await asyncio.gather(
        adapter.get_or_create_tag("racey"),
        adapter.get_or_create_tag("racey"),
        adapter.get_or_create_tag("racey"),
    )
    ids = {t.id for t in results}
    assert len(ids) == 1


async def test_concurrent_get_or_create_tag_different_names(adapter: PostgresAdapter) -> None:
    """Concurrent get_or_create_tag for different names produce distinct tags."""
    results = await asyncio.gather(
        adapter.get_or_create_tag("foo"),
        adapter.get_or_create_tag("bar"),
        adapter.get_or_create_tag("baz"),
    )
    ids = {t.id for t in results}
    names = {t.name for t in results}
    assert len(ids) == 3
    assert names == {"foo", "bar", "baz"}
