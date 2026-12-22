"""D2 (design D02): agent status from key use, names in diffs, a preview for creates."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from notesmcp.aggregator import AggregatorService
from notesmcp.security import api_keys as ak
from notesmcp.security.scope import Actor, acting_as
from notesmcp.services import agents, inbox
from tests.web.conftest import _build_aggregator

AGENT = Actor(prefix="nmk_x", label="claude-laptop", scope="write")
NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


@pytest.mark.parametrize(
    ("last_used", "status"),
    [
        (None, "never"),
        (NOW - timedelta(minutes=1), "active"),
        (NOW - timedelta(minutes=4, seconds=59), "active"),
        (NOW - timedelta(minutes=5, seconds=1), "idle"),
        (NOW - timedelta(days=3), "idle"),
        ((NOW - timedelta(minutes=2)).isoformat(), "active"),
        ((NOW - timedelta(hours=2)).replace(tzinfo=None).isoformat(), "idle"),
    ],
)
def test_s01_a_key_is_active_for_five_minutes_after_use(last_used: object, status: str) -> None:
    assert agents.key_status(last_used, NOW) == status  # type: ignore[arg-type]


async def test_s01_connected_keys_report_status_and_live_count(agg: AggregatorService) -> None:
    await ak.mint(agg.cache, label="used", scope="write", expires_at=None, kind="agent")
    await ak.mint(agg.cache, label="unused", scope="write", expires_at=None, kind="agent")
    minted = await ak.mint(agg.cache, label="busy", scope="write", expires_at=None, kind="agent")
    assert await ak.verify(agg.cache, token=minted.token) is not None  # records a use
    out = await agents.connected_keys(agg)
    by_label = {k["label"]: k["status"] for k in out["items"]}
    assert by_label["busy"] == "active" and by_label["unused"] == "never"
    assert out["live_now"] == 1


async def test_s02_a_project_move_names_the_projects(agg: AggregatorService) -> None:
    home = await agg.create_project("Home")
    item = await agg.add_item(title="paint the door", is_task=True)
    with acting_as(AGENT):
        await agg.set_project(item.id, home.id)
    out = await inbox.list_changes(agg, limit=50, review="pending")
    assert out["names"] == {str(home.id): "Home"}
    feed = await inbox.list_changes(agg, limit=10, days=7)
    assert feed["names"] == {str(home.id): "Home"}


async def test_s02_no_ids_means_no_names(agg: AggregatorService) -> None:
    item = await agg.add_item(title="plain", is_task=True)
    with acting_as(AGENT):
        await agg.update_item(item.id, title="plain, edited")
    assert (await inbox.list_changes(agg, limit=50, review="pending"))["names"] == {}


async def test_s03_a_created_item_comes_with_a_preview(agg: AggregatorService) -> None:
    home = await agg.create_project("Home")
    with acting_as(AGENT):
        await agg.add_item(
            title="Summary of vendor call",
            body="Agreed on the new price.\n\nSecond paragraph " + "x" * 300,
            is_task=True,
            project_id=home.id,
            due_at=datetime.now(UTC) + timedelta(days=3),
        )
    (change,) = (await inbox.list_changes(agg, limit=50, review="pending"))["items"]
    preview = change["preview"]
    assert preview["title"] == "Summary of vendor call" and preview["project_name"] == "Home"
    assert preview["is_task"] is True and preview["due_at"]
    assert preview["excerpt"].startswith("Agreed on the new price.") and preview[
        "excerpt"
    ].endswith("…")
    assert len(preview["excerpt"]) <= 161


async def test_s03_other_edits_have_no_preview(agg: AggregatorService) -> None:
    item = await agg.add_item(title="plain", is_task=True)
    with acting_as(AGENT):
        await agg.update_item(item.id, title="edited")
    (change,) = (await inbox.list_changes(agg, limit=50, review="pending"))["items"]
    assert change["preview"] is None
