"""The login limiter counts sign-in attempts, not page loads."""

from __future__ import annotations

import asyncio

import pytest
from veloce import FixedWindow, TestClient

from notesmcp.web import app as app_module
from notesmcp.web.app import create_app
from tests.web.conftest import _build_aggregator

_LIMIT = 2


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setitem(
        app_module._RATE_LIMIT_OVERRIDES, "/settings/login", FixedWindow(limit=_LIMIT, window=60)
    )
    return TestClient(create_app(service=asyncio.run(_build_aggregator())))


def test_page_loads_never_spend_the_login_budget(client: TestClient) -> None:
    statuses = [client.get("/settings/login").status_code for _ in range(_LIMIT * 4)]
    assert statuses == [200] * (_LIMIT * 4)


def test_page_loads_leave_the_attempt_budget_intact(client: TestClient) -> None:
    for _ in range(_LIMIT * 3):
        client.get("/settings/login")
    first = client.post("/settings/login", data={"passphrase": "wrong", "next": "/"})
    assert first.status_code != 429


def test_repeated_attempts_are_still_limited(client: TestClient) -> None:
    codes = [
        client.post("/settings/login", data={"passphrase": "wrong", "next": "/"}).status_code
        for _ in range(_LIMIT + 1)
    ]
    assert codes[-1] == 429
    assert 429 not in codes[:_LIMIT]
