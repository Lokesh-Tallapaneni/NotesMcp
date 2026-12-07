"""A provider that keeps repeats itself is found by the SET_REPEAT capability, not by name."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from notesmcp.core.errors import ValidationError
from notesmcp.core.recurrence import Rule
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource
from notesmcp.registry import Capability, Display, ProviderSpec, SyncPolicy, lookup
from notesmcp.services import recurrence
from notesmcp.services.items import item_view
from tests.web.conftest import _build_aggregator

_SCHEMA = CredentialSchema(source="fakerep", title="Fake Repeat", fields=())


class _FakeRepeatSource(BaseSource):
    name = "fakerep"
    is_remote = True
    CREDENTIAL_SCHEMA = _SCHEMA

    def __init__(self) -> None:
        self.calls: list[str | None] = []

    async def set_repeat(
        self, *, external_id: str, external_url: str | None, phrase: str | None
    ) -> None:
        self.calls.append(phrase)

    @staticmethod
    def format_repeat(rule: Rule) -> str:
        return f"fake/{rule.key()}"

    @staticmethod
    def repeat_label(payload: Mapping[str, Any]) -> str | None:
        return str(payload["cadence"]) if payload.get("cadence") else None


_SPEC = ProviderSpec(
    name="fakerep",
    title="Fake Repeat",
    display=Display(short_code="FR"),
    credentials=_SCHEMA,
    load_source=lambda: _FakeRepeatSource,
    sync=SyncPolicy(stale_secs=60, ratelimit_floor=0),
    capabilities=frozenset({Capability.SET_REPEAT}),
)


@pytest.fixture(autouse=True)
def _register(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lookup, "_SPECS", MappingProxyType({**lookup._SPECS, "fakerep": _SPEC}))


async def _remote_task(source: str, payload: dict[str, Any] | None = None) -> tuple[Any, str]:
    agg = await _build_aggregator()
    item = await agg.add_item(title="Water plants", is_task=True)
    await agg.cache._require_conn().execute(
        "UPDATE items SET source = ?, external_id = 'r1', external_url = 'https://x.test/r1', "
        "raw_payload = ? WHERE id = ?",
        (source, json.dumps(payload or {}), str(item.id)),
    )
    return agg, str(item.id)


async def test_a_fake_provider_with_set_repeat_receives_its_own_phrase() -> None:
    agg, item_id = await _remote_task("fakerep")
    fake = _FakeRepeatSource()
    agg._sources["fakerep"] = fake
    out = await recurrence.set_recurrence(agg, item_id, "every other week")
    assert out == {"repeat": {"rule": None, "label": "fake/weeks:2", "managed_by": "fakerep"}}
    assert fake.calls == ["fake/weeks:2"]


async def test_the_item_page_reads_the_fake_providers_repeat() -> None:
    agg, item_id = await _remote_task("fakerep", {"cadence": "every full moon"})
    view = await item_view(agg, item_id)
    assert view["repeat"] == {"rule": None, "label": "every full moon", "managed_by": "fakerep"}


async def test_a_provider_without_the_capability_is_refused_with_the_same_words() -> None:
    agg, item_id = await _remote_task("azure")
    with pytest.raises(ValidationError) as caught:
        await recurrence.check_recurrence(agg, item_id, "daily")
    assert caught.value.reason == (
        "repeating is available for local, Todoist and Fake Repeat tasks; this one lives in azure"
    )


def test_core_recurrence_does_not_name_todoist() -> None:
    core_recurrence = Path(recurrence.__file__).parents[1] / "core" / "recurrence.py"
    assert "todoist" not in core_recurrence.read_text("utf-8").lower()
