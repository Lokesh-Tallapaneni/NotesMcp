"""Agent inbox tests: approval is covered in tests/services/test_agent_chats_routing.py."""

import pytest


@pytest.fixture(autouse=True)
def _inbox_without_approval(agents_talk_without_approval: None) -> None:
    """Two agents' messages arrive at once here, as in an Auto chat."""
