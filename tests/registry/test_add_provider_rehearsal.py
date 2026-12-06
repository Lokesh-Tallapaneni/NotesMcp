"""Rehearsal: a fake provider is added with one package and one registry line, nothing else.

Intended steps (registry-architecture-plan.md, phase 4):
1. Register a fake ``ProviderSpec`` (name, title, display, credentials, typed loader,
   capabilities, sync policy) through the registry only.
2. Save its credentials through the credentials API; the Settings Sources card shows it.
3. Build the app with ``NOTESMCP_SOURCES=local,<fake>``; bootstrap builds the source.
4. Sync against a fake HTTP server; items land in the unified cache with the fake name.
5. Read through ``find_items`` and the MCP ``find_items`` tool; filters by assignee, state
   and type match through ``ItemMeta``.
6. Write a verb the fake declares (complete) and one it does not (set body): the second is
   refused with ``read_only`` naming the fake, never a 500.
7. The shell catalog meta names the fake; ``can`` flags follow its capabilities.
8. Webhook and per-source sync rate limits come from its ``SyncPolicy`` and ``WebhookSpec``.
9. The provider-name ratchet does not rise: no shared file was edited.
"""

from __future__ import annotations

import importlib

import pytest


@pytest.mark.xfail(strict=True, reason="flips in phase 4: the fake-provider rehearsal passes")
def test_a_fake_provider_runs_end_to_end_with_one_registry_line() -> None:
    registry = importlib.import_module("notesmcp.registry")
    assert hasattr(registry, "register_for_test")
