from __future__ import annotations

import pytest

from notesmcp.adapters.github import GitHubAdapter

pytestmark = pytest.mark.asyncio


async def test_github_backend_info_shape(adapter: GitHubAdapter) -> None:
    info = await adapter.backend_info()
    assert info["backend"] == "github"
    assert info["is_remote"] is True
    assert info["identity"].get("repo")
    flat = " ".join(info["identity"].values()).lower()
    assert "token" not in flat and "ghp_" not in flat
