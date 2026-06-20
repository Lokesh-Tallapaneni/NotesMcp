"""Conformance tests — enforce the registry contracts the type system can't.

Parametrized over every registered ``@source_provider`` so a new contributor
who skips a contract (missing ``CREDENTIAL_SCHEMA``, sync rather than async
``from_credentials``, source holding an ``httpx.AsyncClient`` without
``close()``) fails CI before the PR merges. The third assertion would have
caught Bug 6 — the Notion/Azure/Todoist sources that originally shipped
without ``close()`` and leaked clients on rebuild.
"""

from __future__ import annotations

import inspect

import pytest

from notesmcp.registry import all_sources, get_source
from notesmcp.registry._state import SourceProviderEntry
from notesmcp.registry.discovery import discover_all


def _registered_source_names() -> tuple[str, ...]:
    discover_all()
    return tuple(entry.name for entry in all_sources())


def _resolve(name: str) -> SourceProviderEntry:
    # Re-discover at call time: earlier tests may have called
    # ``_reset_for_tests`` which evicts source modules from ``sys.modules``;
    # the class object captured at collection time would then have a stale
    # ``__module__`` that ``inspect.getsource`` can't resolve.
    discover_all()
    entry = get_source(name)
    assert entry is not None, f"source {name!r} not registered after discover_all()"
    return entry


def _holds_httpx_client(cls: type) -> bool:
    """Detect whether ``cls`` keeps a long-lived httpx-backed client as an attribute.

    Scans the class source for an instance-attribute assignment that captures
    either an ``httpx.AsyncClient(...)`` directly or a private wrapper class
    matching ``_XxxClient(...)`` — the pattern NotionSource / AzureSource /
    TodoistSource use. Factory-style helpers that return a fresh client per
    call (``def _http(self) -> httpx.AsyncClient: return httpx.AsyncClient(...)``)
    do not match: there is nothing long-lived to leak. False negatives are
    acceptable; false positives surface a real review question rather than
    silently letting Bug 6 land again.
    """
    try:
        src = inspect.getsource(cls)
    except (OSError, TypeError):
        return False
    for line in src.splitlines():
        stripped = line.strip()
        if not stripped.startswith("self."):
            continue
        if "=" not in stripped:
            continue
        if "httpx.AsyncClient(" in stripped:
            return True
        # NotionSource/AzureSource/TodoistSource: self._client = _XxxClient(...)
        if " = _" in stripped and "Client(" in stripped:
            return True
    return False


@pytest.mark.parametrize("name", _registered_source_names())
def test_source_has_credential_schema(name: str) -> None:
    entry = _resolve(name)
    assert hasattr(entry.cls, "CREDENTIAL_SCHEMA"), (
        f"source {entry.name!r} missing class-level CREDENTIAL_SCHEMA"
    )
    schema = entry.cls.CREDENTIAL_SCHEMA
    assert schema.source == entry.name, (
        f"source {entry.name!r}: CREDENTIAL_SCHEMA.source is {schema.source!r}, "
        f"must equal registered name"
    )


@pytest.mark.parametrize("name", _registered_source_names())
def test_source_has_from_credentials(name: str) -> None:
    entry = _resolve(name)
    assert hasattr(entry.cls, "from_credentials"), (
        f"source {entry.name!r} missing from_credentials classmethod"
    )
    assert inspect.iscoroutinefunction(entry.cls.from_credentials), (
        f"source {entry.name!r}: from_credentials must be async (it does I/O)"
    )


@pytest.mark.parametrize("name", _registered_source_names())
def test_source_close_when_holds_httpx_client(name: str) -> None:
    entry = _resolve(name)
    if not _holds_httpx_client(entry.cls):
        pytest.skip(f"{entry.name}: holds no httpx-backed client")
    assert hasattr(entry.cls, "close"), (
        f"source {entry.name!r} holds an httpx-backed client but exposes no "
        f"close() method — AggregatorService.rebuild_source will leak the "
        f"client (the rule that would have caught Bug 6 at CI)"
    )


@pytest.mark.parametrize("name", ["notion", "azure", "todoist"])
def test_holds_httpx_client_detects_known_httpx_sources_after_registry_reset(
    name: str,
) -> None:
    # Regression: a previous iteration captured source classes at parametrize
    # collection time. When ``_reset_for_tests`` evicted source modules from
    # ``sys.modules`` mid-run, ``inspect.getsource`` raised TypeError on the
    # stale class and ``_holds_httpx_client`` returned False — silently
    # skipping the Bug-6 guard. Resolving the class fresh per case must
    # detect the long-lived client even right after a reset.
    from notesmcp.registry._state import _reset_for_tests

    _reset_for_tests()
    _reset_for_tests()

    entry = _resolve(name)
    assert _holds_httpx_client(entry.cls), (
        f"{name!r}: long-lived httpx client not detected after registry reset"
    )
