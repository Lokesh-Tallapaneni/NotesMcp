"""What the UI may offer on an item is decided on the server, by the rule the write gate uses."""

from __future__ import annotations

import asyncio

import pytest

from notesmcp.aggregator import write_base
from notesmcp.registry import lookup
from notesmcp.registry.spec import VERB_CAPABILITY
from notesmcp.services.catalog import CAN_KEYS, LOCAL_ONLY, PROVIDER_FLAGS, item_can, source_catalog
from tests.web.conftest import aggregator_app

H = {"X-Requested-With": "NotesMCP"}
REMOTE = [name for name in lookup.names() if name != "local"]


def test_a_local_item_can_do_everything_but_provider_comments() -> None:
    can = item_can("local")
    assert set(can) == set(CAN_KEYS)
    assert {k for k, v in can.items() if not v} == {"comments", "add_comment"}


@pytest.mark.parametrize("name", REMOTE)
def test_a_provider_item_can_do_what_the_write_gate_allows(name: str) -> None:
    can = item_can(name)
    for flag, op in PROVIDER_FLAGS.items():
        if op in write_base.REMOTE_OPS:
            assert can[flag] is write_base._declares(name, op), (name, flag)
        else:
            assert can[flag] is (VERB_CAPABILITY[op] in lookup.capabilities(name))
    assert not any(can[flag] for flag in LOCAL_ONLY), name


def test_an_unregistered_source_can_do_nothing() -> None:
    assert not any(item_can("nosuchprovider").values())


def test_the_catalog_carries_each_providers_flags() -> None:
    for entry in source_catalog()["providers"]:
        assert entry["can"] == item_can(entry["name"])


def test_the_item_view_carries_the_items_flags() -> None:
    svc, c = aggregator_app()
    item = asyncio.run(svc.add_item(title="t", is_task=True))
    view = c.get(f"/api/ui/items/{item.id}/view", headers=H).json()
    assert view["can"] == item_can("local")


def test_nav_sources_carry_their_title_and_short_code() -> None:
    _, c = aggregator_app()
    sources = c.get("/api/ui/nav/counts", headers=H).json()["sources"]
    assert sources
    for s in sources:
        spec = lookup.get(s["name"])
        assert (s["title"], s["short_code"], s["hide_ref"]) == (
            spec.title,
            spec.display.short_code,
            spec.display.hide_ref,
        )
