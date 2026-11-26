import os
import sys

import pytest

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
