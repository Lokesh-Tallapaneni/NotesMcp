"""A bug answers in the documented error shape, and the framework's own answers are unchanged."""

from __future__ import annotations

from typing import Any

import pytest

from notesmcp.services import today as today_service


def test_a_crash_answers_with_code_internal_and_hides_the_cause(
    client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(agg: Any) -> Any:
        raise RuntimeError("boom secret")

    monkeypatch.setattr(today_service, "today_view", boom)
    r = client.get("/api/ui/today/view")
    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "internal" and "request_id" in body["details"]
    assert "secret" not in r.text


def test_a_missing_route_is_still_a_404(client: Any) -> None:
    r = client.get("/api/v1/no-such-route")
    assert r.status_code == 404


def test_a_missing_item_keeps_its_code(client: Any) -> None:
    r = client.get("/api/v1/items/01JZZZZZZZZZZZZZZZZZZZZZZZ")
    assert (r.status_code, r.json()["code"]) == (404, "not_found")


def test_a_wrong_method_is_not_a_500(client: Any) -> None:
    assert client.delete("/api/ui/today/view").status_code in (404, 405)
