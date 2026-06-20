"""Unit coverage for the registry mount glue."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from notesmcp.registry._state import _reset_for_tests
from notesmcp.registry.mount import mount_all


def test_mount_all_registers_each_operation_route() -> None:
    """Every ``@operation`` with ``expose_as_http=True`` gets an ``add_route`` call."""
    _reset_for_tests()
    app: Any = MagicMock()
    app.state = MagicMock()
    service: Any = MagicMock()

    mount_all(app, service)

    # Discovery imports notesmcp.operations.*; Stage 2 ships 10 HTTP-exposed
    # entries. The exact list is verified by tests/mcp_server/test_wire.py;
    # here we assert mount_all wired *some* routes onto the app.
    assert app.add_route.called, "mount_all should register at least one route"
    assert app.state.service is service
