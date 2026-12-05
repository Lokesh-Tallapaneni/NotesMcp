import os
import sys

import pytest

import notesmcp.config as config
from notesmcp.config import config_toml_path as _real_config_toml_path

_SKIP_POSTGRES = os.environ.get("NOTESMCP_SKIP_POSTGRES") == "1"


# On Windows, psycopg3 async requires SelectorEventLoop, not the default ProactorEventLoop.
# Apply this policy session-wide so it covers all async tests in the project.
if sys.platform == "win32":
    import asyncio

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


@pytest.fixture(autouse=True)
def _http_retries_do_not_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The one retry after a 429 or 5xx skips its wait, so a test answering 503 stays fast."""
    from notesmcp.adapters import _http_base

    async def no_wait(seconds: float) -> None:
        return None

    monkeypatch.setattr(_http_base, "_retry_sleep", no_wait)
