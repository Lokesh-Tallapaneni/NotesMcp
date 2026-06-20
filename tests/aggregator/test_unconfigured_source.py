from __future__ import annotations

import pytest

from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.credentials.errors import NotConfiguredError
from notesmcp.credentials.schema import CredentialField, CredentialSchema

SCHEMA = CredentialSchema(
    source="github",
    title="GitHub",
    fields=(
        CredentialField(
            key="token", env_var="X_TOKEN", label="Token", kind="secret", required=True
        ),
    ),
)


def test_name_and_schema_exposed() -> None:
    s = UnconfiguredSource(name="github", schema=SCHEMA)
    assert s.name == "github"
    assert s.is_remote is True
    assert s.CREDENTIAL_SCHEMA is SCHEMA


@pytest.mark.asyncio
async def test_health_check_signals_not_configured() -> None:
    s = UnconfiguredSource(name="github", schema=SCHEMA)
    hc = await s.health_check()
    assert hc.healthy is False
    assert hc.exc_class == "NotConfiguredError"


@pytest.mark.asyncio
async def test_sync_raises_not_configured() -> None:
    s = UnconfiguredSource(name="notion", schema=SCHEMA)
    with pytest.raises(NotConfiguredError) as ei:
        await s.sync(since=None, identity=None)
    assert ei.value.source == "notion"


@pytest.mark.asyncio
async def test_sync_status_returns_empty_card() -> None:
    s = UnconfiguredSource(name="github", schema=SCHEMA)
    status = await s.sync_status()
    assert status.name == "github"
    assert status.items_cached == 0
    assert status.last_sync_at is None
    assert status.last_error is None


@pytest.mark.asyncio
async def test_backend_info_marks_unconfigured() -> None:
    s = UnconfiguredSource(name="azure", schema=SCHEMA)
    info = await s.backend_info()
    assert info["configured"] is False
    assert info["backend"] == "azure"
