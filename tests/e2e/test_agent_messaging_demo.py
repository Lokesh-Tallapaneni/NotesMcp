"""scripts/agent_messaging_demo.py runs end to end against a live server, so it cannot drift."""

import importlib.util
from pathlib import Path

import pytest

from tests.e2e.test_connect_wizard import Server, unlocked  # noqa: F401

pytestmark = pytest.mark.e2e


async def test_the_agent_messaging_demo_completes(unlocked: Server) -> None:  # noqa: F811
    path = Path(__file__).resolve().parents[2] / "scripts" / "agent_messaging_demo.py"
    spec = importlib.util.spec_from_file_location("agent_messaging_demo", path)
    assert spec and spec.loader
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    demo.BASE_URL = unlocked.base_url
    await demo.main()
