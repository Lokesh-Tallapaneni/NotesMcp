import asyncio
import os
import sys
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest

import notesmcp.config as config
from notesmcp.cache._host import CacheBase
from notesmcp.config import config_toml_path as _real_config_toml_path
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import DatabaseUrl

_SKIP_POSTGRES = os.environ.get("NOTESMCP_SKIP_POSTGRES") == "1"


# On Windows, psycopg3 async requires SelectorEventLoop, not the default ProactorEventLoop.
# Apply this policy session-wide so it covers all async tests in the project.
if sys.platform == "win32":

    @pytest.fixture(scope="session")
    def event_loop_policy():
        return asyncio.WindowsSelectorEventLoopPolicy()


class _ExternalPostgres:
    """A Postgres server that is already running (a hosted one), in place of a container."""

    def __init__(self, admin_url: str) -> None:
        self._admin_url = admin_url

    def get_connection_url(self, driver: str | None = None) -> str:
        return self._admin_url


@pytest.fixture(scope="session")
def postgres_container():
    if _SKIP_POSTGRES:
        pytest.skip("NOTESMCP_SKIP_POSTGRES=1")
    # A hosted server (Supabase, Neon) whose user may create databases: postgresql://.../postgres.
    external = os.environ.get("NOTESMCP_TEST_POSTGRES_URL")
    if external:
        yield _ExternalPostgres(external)
        return
    from testcontainers.postgres import PostgresContainer

    # Throwaway data: waiting for the disk on every commit only makes the suite slower.
    server = PostgresContainer("postgres:16-alpine").with_command(
        "postgres -c fsync=off -c synchronous_commit=off -c full_page_writes=off"
    )
    with server as pg:
        yield pg


@pytest.fixture(scope="session", autouse=True)
def _postgres_suite(request: pytest.FixtureRequest) -> Iterator[None]:
    """On NOTESMCP_TEST_DATABASE=postgres, every ``make_cache`` uses the session's server."""
    from tests.databases import ON_POSTGRES, drop_template, use_postgres_server

    if ON_POSTGRES:
        container = request.getfixturevalue("postgres_container")
        use_postgres_server(container.get_connection_url(driver=None))
    yield
    if ON_POSTGRES:
        drop_template()


@pytest.fixture(scope="module", autouse=True)
def _postgres_databases_per_module() -> Iterator[None]:
    """A module's test databases are dropped when it ends: a module-scoped app outlives the test
    that created its database."""
    from tests.databases import ON_POSTGRES, drop_test_databases

    yield
    if ON_POSTGRES:
        drop_test_databases()


@pytest.fixture(autouse=True)
def _a_postgres_database_per_test() -> Iterator[None]:
    """On a Postgres run the server a test starts opens a database of its own.

    In process, the server's sqlite_path names the same database ``make_cache`` gives that path,
    so a test that seeds through one and checks through the other sees one store. A subprocess
    gets the per-test URL from the environment.
    """
    from notesmcp.config import Settings, reveal
    from notesmcp.storage.url import parse_database_url
    from tests.databases import (
        ON_POSTGRES,
        create_test_database,
        forget_test_paths,
        postgres_database_for,
    )

    if not ON_POSTGRES:
        yield
        return
    default = create_test_database()
    chosen = Settings.database

    def database(self: Settings) -> DatabaseUrl:
        if reveal(self.database_url) not in ("", default):
            return chosen(self)
        return parse_database_url(postgres_database_for(self.sqlite_path))

    # Its own MonkeyPatch: undone after the test's, whose patches (a slow DNS) must not reach
    # the next test's setup.
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("NOTESMCP_DATABASE_URL", default)
        patch.setattr(Settings, "database", database)
        yield
    forget_test_paths()


# How the test run is configured (CI, wt.sh); any other NOTESMCP_ variable is the developer's.
_RUN_SETTINGS = frozenset(
    {"NOTESMCP_SKIP_POSTGRES", "NOTESMCP_TEST_DATABASE", "NOTESMCP_TEST_POSTGRES_URL"}
)


@pytest.fixture(scope="session", autouse=True)
def _tests_start_from_a_clean_environment(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    """Settings see only what a test sets: never the developer's NOTESMCP_ variables, the ``.env``
    in the folder pytest started in, or the real config folder and its master.key.

    Session-wide, so module fixtures see it too, and subprocesses inherit the environment and the
    empty working folder. The in-process test client sends ``Host: testserver``; the server
    trusts it only when declared, as an operator declares a LAN name.
    """
    start = tmp_path_factory.mktemp("clean-start")
    (start / "config").mkdir()
    with pytest.MonkeyPatch.context() as patch:
        for name in [n for n in os.environ if n.startswith("NOTESMCP_")]:
            if name not in _RUN_SETTINGS:
                patch.delenv(name)
        patch.setenv("NOTESMCP_CONFIG_DIR", str(start / "config"))
        patch.setenv("NOTESMCP_ALLOWED_HOSTS", "testserver,testclient")
        patch.chdir(start)
        yield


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


def _cache_classes() -> list[type[CacheBase]]:
    found: list[type[CacheBase]] = []
    pending: list[type[CacheBase]] = [CacheBase]
    while pending:
        cls = pending.pop()
        found.append(cls)
        pending.extend(cls.__subclasses__())
    return found


@contextmanager
def closing_leftover_caches(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Close every cache opened inside the block that is still open when it ends."""
    # Strong references: a cache collected mid-test would warn and stop its thread off-loop.
    opened: list[CacheBase] = []

    def tracking(open_: Callable[[CacheBase], Awaitable[None]]) -> Callable[..., Any]:
        async def open_and_track(self: CacheBase) -> None:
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
        # Only SQLite's threads must be stopped; a Postgres test database is dropped with its
        # connections, and its pool belongs to the test's loop, which has ended.
        leftovers = [c for c in opened if c._db.is_open and c._db.backend is Backend.SQLITE]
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
    from notesmcp.adapters import http_base

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(http_base, "_retry_sleep", no_wait)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """A ``sqlite_only`` test is skipped on a Postgres run, with the reason it gives."""
    if os.environ.get("NOTESMCP_TEST_DATABASE", "sqlite") != "postgres":
        return
    for item in items:
        marker = item.get_closest_marker("sqlite_only")
        if marker is not None:
            reason = marker.kwargs.get("reason") or (marker.args[0] if marker.args else "")
            if not reason:
                raise pytest.UsageError(f"{item.nodeid}: sqlite_only needs a reason")
            item.add_marker(pytest.mark.skip(reason=f"SQLite only: {reason}"))


@pytest.fixture
def agents_talk_without_approval(monkeypatch: pytest.MonkeyPatch) -> None:
    """New pair chats start in Auto, for tests of the inbox rather than of approval."""
    from notesmcp.agents import chat_routing

    monkeypatch.setattr(chat_routing, "NEW_PAIR_CHAT_MODE", "auto")
