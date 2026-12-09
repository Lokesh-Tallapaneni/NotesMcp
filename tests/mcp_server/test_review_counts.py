"""review totals and agent_context counts are exact, not the size of a capped list."""

from __future__ import annotations

import pytest

from notesmcp.aggregator import views
from notesmcp.services import agent_context as briefing
from tests.mcp_server._helpers import McpToolError, make_server, make_service, mcp_call


async def _server_with_tasks(n: int):  # type: ignore[no-untyped-def]
    svc = await make_service()
    for i in range(n):
        await svc.add_item(title=f"task {i}", body="x" * 400, is_task=True)
    return await make_server(svc)


async def test_review_totals_count_past_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    # get_review reads each bucket a page at a time, so the Review page's fetch cap is no limit.
    monkeypatch.setattr(views, "REVIEW_BUCKET_LIMIT", 3)
    server = await _server_with_tasks(5)
    out = await mcp_call(server, "get_review", since="2000-01-01", limit=3)
    assert out["totals"]["created"] == 5 and out["totals"]["still_open"] == 5
    assert len(out["created"]) == 3 and out["truncated"]["created"] is True


async def test_review_limit_and_compact_shrink_the_lists() -> None:
    server = await _server_with_tasks(4)
    full = await mcp_call(server, "get_review", since="2000-01-01", compact=False)
    small = await mcp_call(server, "get_review", since="2000-01-01", limit=2)
    assert len(full["created"]) == 4 and full["truncated"]["created"] is False
    assert len(small["created"]) == 2 and small["truncated"]["created"] is True
    assert small["totals"]["created"] == 4
    assert len(small["created"][0]["body"]) < len(full["created"][0]["body"])


async def test_review_refuses_a_limit_below_one() -> None:
    server = await _server_with_tasks(1)
    with pytest.raises(McpToolError) as ctx:
        await mcp_call(server, "get_review", since="2000-01-01", limit=0)
    assert ctx.value.code == "validation"


async def test_agent_context_counts_are_full_bucket_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(briefing, "AGENT_CONTEXT_INBOX_CAP", 2)
    server = await _server_with_tasks(5)
    out = await mcp_call(server, "get_agent_context")
    assert len(out["inbox"]) == 2 and out["counts"]["inbox"] == 5


async def test_agent_context_limit_and_compact() -> None:
    server = await _server_with_tasks(5)
    out = await mcp_call(server, "get_agent_context", limit=1, compact=True)
    assert len(out["inbox"]) == 1 and out["counts"]["inbox"] == 5
    assert out["inbox"][0]["body_truncated"] is True
