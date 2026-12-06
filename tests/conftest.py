import asyncio
import os
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

import notesmcp.config as config
from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.config import config_toml_path as _real_config_toml_path

_SKIP_POSTGRES = os.environ.get("NOTESMCP_SKIP_POSTGRES") == "1"


# On Windows, psycopg3 async requires SelectorEventLoop, not the default ProactorEventLoop.
# Apply this policy session-wide so it covers all async tests in the project.
if sys.platform == "win32":

    @pytest.fixture(scope="session")
    def event_loop_policy():
        return asyncio.WindowsSelectorEventLoopPolicy()


@pytest.fixture(scope="session")
def postgres_container():
    if _SKIP_POSTGRES:
        pytest.skip("NOTESMCP_SKIP_POSTGRES=1")
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine") as pg:
        yield pg


@pytest.fixture(autouse=True)
def _server_zone_is_utc_in_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests run on UTC days unless they set NOTESMCP_TIMEZONE or patch the detection themselves.

    Without NOTESMCP_TIMEZONE the server uses this computer's zone, which differs per machine.
    """
    import notesmcp.config as config

    monkeypatch.setattr(config, "detect_local_zone", lambda: "UTC")


@pytest.fixture(autouse=True)
def _no_user_config_toml(
    monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory
) -> None:
    """Settings never read the developer's own config.toml; use ``config_toml`` to test it."""
    absent = tmp_path_factory.getbasetemp() / "no-config" / "config.toml"
    monkeypatch.setattr(config, "config_toml_path", lambda: absent)


@pytest.fixture
def config_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    """Read config.toml from the config directory again (``NOTESMCP_CONFIG_DIR``)."""
    monkeypatch.setattr(config, "config_toml_path", _real_config_toml_path)


def _cache_classes() -> list[type[SqliteCacheBase]]:
    found: list[type[SqliteCacheBase]] = []
    pending: list[type[SqliteCacheBase]] = [SqliteCacheBase]
    while pending:
        cls = pending.pop()
        found.append(cls)
        pending.extend(cls.__subclasses__())
    return found


@contextmanager
def closing_leftover_caches(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Close every cache opened inside the block that is still open when it ends."""
    # Strong references: a cache collected mid-test would warn and stop its thread off-loop.
    opened: list[SqliteCacheBase] = []

    def tracking(open_: Callable[[SqliteCacheBase], Awaitable[None]]) -> Callable[..., Any]:
        async def open_and_track(self: SqliteCacheBase) -> None:
            opened.append(self)
            await open_(self)

        return open_and_track

    # Subclasses get their own wrapped copy of open(), so each one is patched.
    for cls in _cache_classes():
        if "open" in vars(cls):
            monkeypatch.setattr(cls, "open", tracking(vars(cls)["open"]))
    try:
        yield
    finally:
        leftovers = [c for c in opened if c._conn is not None or c._writer is not None]
        if leftovers:

            async def close_all() -> None:
                for cache in leftovers:
                    await cache.close()

            asyncio.run(close_all())
        opened.clear()


@pytest.fixture(autouse=True)
def _close_caches_left_open(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """aiosqlite threads are not daemons: one left running keeps pytest from exiting."""
    with closing_leftover_caches(monkeypatch):
        yield


@pytest.fixture(autouse=True)
def _http_retries_do_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one retry after a 429 or 5xx skips its wait, so a test answering 503 stays fast."""
    from notesmcp.adapters import _http_base

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(_http_base, "_retry_sleep", no_wait)
