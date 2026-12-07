"""GET /api/v1/dates/parse: the date picker's plain-words preview."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401


def _parse(client: TestClient, text: str) -> dict:  # noqa: F811
    response = client.get("/api/v1/dates/parse", params={"text": text})
    assert response.status_code == 200, response.text
    return response.json()


def _refused(client: TestClient, text: str) -> dict:  # noqa: F811
    response = client.get("/api/v1/dates/parse", params={"text": text})
    assert response.status_code == 422, response.text
    return response.json()["details"]


def test_an_iso_date_is_read_exactly(client: TestClient) -> None:  # noqa: F811
    assert _parse(client, "2030-05-17")["date"] == "2030-05-17"


def test_plain_words_resolve_to_a_future_date(client: TestClient) -> None:  # noqa: F811
    data = _parse(client, "tomorrow")
    assert data["days_from_today"] in {0, 1, 2}
    assert data["date"] >= datetime.now(UTC).date().isoformat()


def test_days_from_today_counts_forward(client: TestClient) -> None:  # noqa: F811
    target = (datetime.now(UTC) + timedelta(days=9)).date().isoformat()
    assert _parse(client, target)["days_from_today"] == 9


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_text_asks_for_a_date(client: TestClient, text: str) -> None:  # noqa: F811
    assert _refused(client, text) == {"field": "text", "reason": "type a date"}


@pytest.mark.parametrize("text", ["not a date at all", "zzzzzz qqq"])
def test_unreadable_text_is_a_422_naming_the_text(client: TestClient, text: str) -> None:  # noqa: F811
    details = _refused(client, text)
    assert details["field"] == "text" and "not a date I can read" in details["reason"]
