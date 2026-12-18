"""An agent's first read fits its tool-result budget by default; the rest stays reachable."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from veloce import TestClient

from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

ITEMS = 200
BODY = "A long meeting note. " * 150  # about 3 KB, like a real note
BUDGET_BYTES = 40_000


def _client(*, overdue: bool = False) -> TestClient:
    svc = asyncio.run(_build_aggregator())

    async def seed() -> None:
        # Overdue tasks fill get_today's overdue bucket; undated ones the briefing's inbox.
        due = datetime.now(UTC) - timedelta(days=3) if overdue else None
        for n in range(ITEMS):
            await svc.add_item(title=f"Task {n}", body=BODY, is_task=True, due_at=due)

    asyncio.run(seed())
    return TestClient(create_app(service=svc))


def _get(client: TestClient, path: str) -> tuple[int, dict[str, Any]]:
    response = client.get(path)
    assert response.status_code == 200, response.text
    return len(response.content), response.json()


def test_the_default_review_and_briefing_fit_an_agents_budget() -> None:
    client = _client()
    review_size, review = _get(client, "/api/v1/queries/review?since=2000-01-01")
    context_size, context = _get(client, "/api/v1/queries/agent-context")
    assert review_size < BUDGET_BYTES and context_size < BUDGET_BYTES, (review_size, context_size)
    assert review["totals"]["created"] == ITEMS and review["next_cursor"]["created"]
    assert len(review["created"]) == 20 and len(review["created"][0]["body"]) < len(BODY)
    assert len(context["inbox"]) == 10 and context["counts"]["inbox"] == ITEMS


def test_the_default_today_fits_an_agents_budget() -> None:
    client = _client(overdue=True)
    size, today = _get(client, "/api/v1/queries/agent-context")
    assert size < BUDGET_BYTES, size
    assert today["totals"]["overdue"] == ITEMS and today["next_cursor"]["overdue"]
    assert len(today["overdue"]) == 10 and len(today["overdue"][0]["body"]) < len(BODY)


def test_full_bodies_and_bigger_pages_are_still_one_argument_away() -> None:
    client = _client()
    _, review = _get(client, "/api/v1/queries/review?since=2000-01-01&limit=50&compact=false")
    _, context = _get(client, "/api/v1/queries/agent-context?limit=30&compact=false")
    assert len(review["created"]) == 50 and review["created"][0]["body"] == BODY
    assert len(context["inbox"]) == 30 and context["inbox"][0]["body"] == BODY
    _, today = _get(_client(overdue=True), "/api/v1/queries/agent-context?limit=60&compact=false")
    assert len(today["overdue"]) == 60 and today["overdue"][0]["body"] == BODY
