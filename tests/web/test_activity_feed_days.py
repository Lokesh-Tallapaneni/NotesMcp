"""The Activity feed's day window is checked like the stats window, never clamped."""

from __future__ import annotations

import pytest
from veloce import TestClient

from tests.web.conftest import client  # noqa: F401

H = {"X-Requested-With": "NotesMCP"}


@pytest.mark.parametrize("days", [0, -5, 366, 1000])
def test_a_window_outside_one_to_365_days_is_refused(client: TestClient, days: int) -> None:  # noqa: F811
    # It was clamped, so days=1000 quietly answered 365 days and days=0 one day.
    r = client.get("/api/v1/activity/feed", params={"days": days}, headers=H)
    assert r.status_code == 422, r.text
    assert "days: must be between 1 and 365" in r.json()["message"]


@pytest.mark.parametrize("days", [1, 30, 365])
def test_a_window_inside_the_range_is_read(client: TestClient, days: int) -> None:  # noqa: F811
    assert client.get("/api/v1/activity/feed", params={"days": days}, headers=H).status_code == 200
