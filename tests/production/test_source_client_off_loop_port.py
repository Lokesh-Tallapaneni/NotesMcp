"""A source builds its HTTP client off the event loop (TLS setup is CPU-heavy).

Ported from ``tests/production/test_event_loop_blocking.py``, whose Todoist case drove the legacy
``TodoistAdapter``; the running path opens the client through ``TodoistSource``.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from notesmcp.cache.unified import UnifiedCache
from notesmcp.config import Settings
from notesmcp.sources.todoist.source import TodoistSource
from tests.providers._context import source_context
from tests.sources.test_todoist_source import _sync_response


async def test_the_todoist_source_builds_its_http_client_off_the_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop_thread = threading.get_ident()
    built_on: list[int] = []
    real = httpx.AsyncClient

    def spy(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        built_on.append(threading.get_ident())
        return real(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", spy)
    cache = UnifiedCache(path=str(tmp_path / "u.db"))
    await cache.open()
    await cache.migrate()
    settings = Settings()
    settings.todoist_token = SecretStr("secret_test")
    try:
        with respx.mock(base_url="https://api.todoist.com", assert_all_called=False) as mock:
            mock.post("/api/v1/sync").mock(
                return_value=httpx.Response(200, json=_sync_response([]))
            )
            result = await TodoistSource(source_context(cache, "todoist", settings)).sync(
                since=None, identity=None
            )
    finally:
        await cache.close()
    assert result.outcome == "ok"
    assert built_on, "no HTTP client was built"
    assert loop_thread not in built_on, "the HTTP client was built on the event loop"
