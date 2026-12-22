"""GET /queries/stats (Insights and Android): counts as the lists show them, a checked window."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from veloce import TestClient

from notesmcp.aggregator.service import AggregatorService
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

H = {"X-Requested-With": "NotesMCP"}


def _three_tasks() -> AggregatorService:
    async def build() -> AggregatorService:
        svc = await _build_aggregator()
        for n in range(3):
            await svc.add_item(title=f"t{n}", is_task=True)
        return svc

    return asyncio.run(build())


def _hidden_items() -> tuple[AggregatorService, str]:
    async def build() -> tuple[AggregatorService, str]:
        svc = await _build_aggregator()
        old = await svc.create_project("Old")
        project = await svc.create_project("Live")
        await svc.add_item(title="open", is_task=True, project_id=project.id)
        await svc.add_item(title="in an archived project", is_task=True, project_id=old.id)
        await svc.archive_project(old.id)
        sleeping = await svc.add_item(title="snoozed", is_task=True)
        await svc.snooze(sleeping.id, datetime.now(UTC) + timedelta(days=2))
        return svc, str(project.id)

    return asyncio.run(build())


def test_stats_count_items_and_reject_a_bad_window() -> None:
    client = TestClient(create_app(service=_three_tasks()))
    out = client.get("/api/v1/queries/stats", headers=H).json()
    assert out["total"] == 3 and out["by_source"]["local"]["total"] == 3
    assert sum(out["created_per_day"].values()) == 3
    assert client.get("/api/v1/queries/stats?days=0", headers=H).status_code == 422


def test_stats_count_what_find_items_lists() -> None:
    # Snoozed items and items in archived projects are hidden from every list, so not counted.
    svc, project_id = _hidden_items()
    client = TestClient(create_app(service=svc))
    stats = client.get("/api/v1/queries/stats", headers=H).json()
    listed = client.get(
        "/api/v1/queries/find-items?is_task=true&done=false&with_total=true", headers=H
    ).json()
    assert stats["total"] == listed["total"] == 1
    assert stats["by_source"]["local"]["open_tasks"] == 1
    assert set(stats["by_project"]) == {project_id}


def _a_busy_week() -> AggregatorService:
    async def build() -> AggregatorService:
        svc = await _build_aggregator()

        async def log(op: str, actor: str, *, agent: bool, diff: bool = True) -> int:
            return await svc.cache.record_item_change(
                item_id="i1",
                op=op,
                actor_prefix=actor,
                actor_label=actor,
                request_id=None,
                by_agent=agent,
                diff={"title": ["a", "b"]} if diff else None,
            )

        # More than the 200 rows the panel used to read from the feed.
        for _ in range(250):
            await log("update_item", "k1", agent=True)
        await svc.cache.mark_change_reviewed(await log("update_item", "k1", agent=True), "accepted")
        await svc.cache.mark_change_reviewed(await log("update_item", "k1", agent=True), "reverted")
        await log("refused:mark_done:write", "k1", agent=True, diff=False)
        await log("update_item", "local", agent=False)
        await log("sync_update", "source:todoist", agent=False)
        old = await log("update_item", "local", agent=False)
        async with svc.cache.transaction():
            await svc.cache._db.execute(
                "UPDATE item_changes SET at = ? WHERE id = ?",
                ((datetime.now(UTC) - timedelta(days=8)).isoformat(), old),
            )
        return svc

    return asyncio.run(build())


def test_stats_count_the_whole_week_of_changes_by_who() -> None:
    client = TestClient(create_app(service=_a_busy_week()))
    week = client.get("/api/v1/queries/stats", headers=H).json()["changes_this_week"]
    # A refused write, a source's own sync and a change older than a week are not counted.
    assert week == {"agents": 252, "you": 1, "kept": 1, "waiting": 250, "undone": 1}
