from __future__ import annotations

import pytest

from notesmcp.aggregator import _stub
from notesmcp.aggregator._stub import UnconfiguredSource
from notesmcp.core.errors import NotConfiguredError
from notesmcp.credentials.schema import CredentialField, CredentialSchema
from notesmcp.registry.spec import CAPABILITY_VERBS

ALL_VERBS = frozenset(v for verbs in CAPABILITY_VERBS.values() for v in verbs)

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


# Verbs the aggregator finds by isinstance on a capability protocol; a stub must not look capable.
_PROTOCOL_VERBS = {"list_comments", "search_remote", "import_remote"}


def test_the_stub_covers_every_capability_verb() -> None:
    assert _stub.ABSENT_ON_STUB == _PROTOCOL_VERBS
    missing = ALL_VERBS - _stub.ABSENT_ON_STUB - set(vars(UnconfiguredSource))
    assert missing == set()
    assert not any(hasattr(UnconfiguredSource, v) for v in _stub.ABSENT_ON_STUB)


@pytest.mark.parametrize("verb", sorted(ALL_VERBS - _PROTOCOL_VERBS - {"handle_webhook"}))
async def test_every_stub_write_verb_refuses_as_not_configured(verb: str) -> None:
    s = UnconfiguredSource(name="todoist", schema=SCHEMA)
    with pytest.raises(NotConfiguredError) as ei:
        await getattr(s, verb)(external_id="1", external_url=None)
    assert ei.value.source == "todoist"


async def test_the_stub_webhook_refuses_without_raising() -> None:
    s = UnconfiguredSource(name="github", schema=SCHEMA)
    result = await s.handle_webhook(headers={}, body=b"", secret=None)
    assert result["accepted"] is False
