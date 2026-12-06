"""The entry point picks its event loop with a loop factory, not the deprecated policy API."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from notesmcp import entrypoint


async def _loop_kind() -> str:
    return type(asyncio.get_running_loop()).__name__


@pytest.mark.skipif(sys.platform != "win32", reason="the Selector switch is Windows-only")
def test_selector_runs_on_a_selector_loop_on_windows() -> None:
    assert entrypoint._run(_loop_kind(), selector=True) == "_WindowsSelectorEventLoop"


def test_without_selector_the_default_loop_is_used() -> None:
    assert entrypoint._run(_loop_kind()) == type(asyncio.new_event_loop()).__name__


def test_the_policy_api_is_not_used() -> None:
    source = Path(entrypoint.__file__).read_text(encoding="utf-8")
    assert "set_event_loop_policy" not in source
