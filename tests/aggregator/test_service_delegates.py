"""The service forwards collaborator methods with Delegate, so their signatures and results stay."""

from __future__ import annotations

import pytest

from notesmcp.aggregator._delegate import Delegate
from notesmcp.aggregator.service import AggregatorService
from notesmcp.aggregator.sync import SyncCollaborator
from notesmcp.aggregator.views import ViewsCollaborator
from notesmcp.aggregator.writes import WritesCollaborator

# Wrappers that add behaviour of their own.
_HAND_WRITTEN = {"rebuild_source"}  # checks the admin scope first


@pytest.mark.parametrize("collaborator", [WritesCollaborator, ViewsCollaborator, SyncCollaborator])
def test_every_forwarded_method_is_a_delegate(collaborator: type) -> None:
    wrappers = sorted(
        name
        for name, attr in vars(AggregatorService).items()
        if not name.startswith("_")
        and callable(getattr(collaborator, name, None))
        and not isinstance(attr, Delegate)
        and name not in _HAND_WRITTEN
    )
    assert wrappers == []


async def test_add_and_remove_dependency_say_whether_anything_changed() -> None:
    from tests.web.conftest import _build_aggregator

    agg = await _build_aggregator()
    try:
        first = await agg.add_item(title="First", is_task=True)
        second = await agg.add_item(title="Second", is_task=True)
        assert await agg.add_dependency(first.id, second.id) is True
        assert await agg.add_dependency(first.id, second.id) is False
        assert await agg.remove_dependency(first.id, second.id) is True
        assert await agg.remove_dependency(first.id, second.id) is False
    finally:
        await agg.cache.close()
