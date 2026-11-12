"""Typed accessors over ``app.state``: what ``create_app`` installs is what the accessors return."""

from __future__ import annotations

import asyncio

from veloce import TestClient

from notesmcp.agents.wake_registry import WakeRegistry
from notesmcp.aggregator import AggregatorService
from notesmcp.config import Settings
from notesmcp.web import state as app_state
from tests.web.conftest import client  # noqa: F401


def test_the_installed_service_and_settings_come_back_typed(client: TestClient) -> None:  # noqa: F811
    app = client.app
    assert isinstance(app_state.service(app), AggregatorService)
    assert isinstance(app_state.app_settings(app), Settings)


def test_background_bookkeeping_is_installed(client: TestClient) -> None:  # noqa: F811
    app = client.app
    assert app_state.bg_tasks(app) == set()
    assert isinstance(app_state.bg_semaphore(app), asyncio.Semaphore)
    assert isinstance(app_state.wake_registry(app), WakeRegistry)


def test_an_app_without_a_wake_registry_reports_none() -> None:
    class _State(dict):  # type: ignore[type-arg]
        def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
            return self[name]

    class _App:
        state = _State()

    assert app_state.wake_registry(_App()) is None


def test_a_missing_service_is_a_loud_error() -> None:
    class _State(dict):  # type: ignore[type-arg]
        def __getattr__(self, name: str):  # type: ignore[no-untyped-def]
            return self[name]

    class _App:
        state = _State()

    try:
        app_state.service(_App())
    except KeyError:
        return
    raise AssertionError("expected KeyError for an app with no service")
