"""Declared capabilities and implemented verbs agree, in both directions.

A verb counts as implemented when the class defines it somewhere other than ``BaseSource``
(whose ``handle_webhook`` only refuses). Every verb is awaited by the aggregator, so it must be
a coroutine function; the pure hooks in ``SYNC_HOOKS`` must not be.
"""

from __future__ import annotations

import inspect
from typing import Any

import pytest

from notesmcp.aggregator.write_base import REMOTE_OPS
from notesmcp.credentials.schema import CredentialSchema
from notesmcp.providers.base import BaseSource
from notesmcp.providers.contract import (
    CommentReadableSource,
    PeopleSource,
    RemoteSearchableSource,
    RemoteWriter,
    WebhookAcceptingSource,
)
from notesmcp.registry import lookup
from notesmcp.registry.spec import (
    CAPABILITY_VERBS,
    REMOTE_WRITES,
    SYNC_HOOKS,
    VERB_CAPABILITY,
    Capability,
    Display,
    ProviderSpec,
    SyncPolicy,
)

ALL_VERBS = frozenset(v for verbs in CAPABILITY_VERBS.values() for v in verbs)


def _protocol_verbs(protocol: type[Any]) -> set[str]:
    return {n for n, v in vars(protocol).items() if not n.startswith("_") and callable(v)}


_PROTOCOLS = (
    RemoteWriter,
    CommentReadableSource,
    RemoteSearchableSource,
    WebhookAcceptingSource,
    PeopleSource,
)


def _parameters(function: Any) -> list[tuple[str, Any]]:
    """Names and kinds the aggregator calls a verb with (``self`` left out)."""
    params = list(inspect.signature(function).parameters.values())[1:]
    return [(p.name, p.kind) for p in params]


def _expected_parameters(verb: str) -> list[tuple[str, Any]] | None:
    owner = next((p for p in _PROTOCOLS if verb in vars(p)), None)
    return _parameters(vars(owner)[verb]) if owner is not None else None


def _implements(cls: type[Any], verb: str) -> bool:
    owner = next((k for k in cls.__mro__ if verb in vars(k)), None)
    return owner is not None and owner is not BaseSource


def contract_violations(spec: ProviderSpec, cls: type[Any]) -> list[str]:
    """Every mismatch between ``spec.capabilities`` and the verbs ``cls`` implements."""
    problems: list[str] = []
    for capability, verbs in CAPABILITY_VERBS.items():
        declared = capability in spec.capabilities
        for verb in verbs:
            present = _implements(cls, verb)
            if declared and not present:
                problems.append(f"{spec.name}: declares {capability.value} but lacks {verb}")
            elif present and not declared:
                problems.append(f"{spec.name}: implements {verb} without {capability.value}")
            elif present and verb in SYNC_HOOKS:
                if inspect.iscoroutinefunction(getattr(cls, verb)):
                    problems.append(f"{spec.name}: {verb} is a hook and must not be async")
            elif present and not inspect.iscoroutinefunction(getattr(cls, verb)):
                problems.append(f"{spec.name}: {verb} is not async")
            expected = _expected_parameters(verb)
            if present and expected is not None and _parameters(getattr(cls, verb)) != expected:
                problems.append(f"{spec.name}: {verb} takes other arguments than the protocol")
    return problems


class _FakeSource(BaseSource):
    name = "fake"
    is_remote = True
    CREDENTIAL_SCHEMA = CredentialSchema(source="fake", title="Fake", fields=())

    async def mark_done(self, *, external_id: str, external_url: str | None) -> None:
        return None

    async def add_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        return None

    async def remove_remote_label(
        self, *, external_id: str, external_url: str | None, label: str
    ) -> None:
        return None


def _fake_spec(capabilities: frozenset[Capability]) -> ProviderSpec:
    return ProviderSpec(
        name="fake",
        title="Fake",
        display=Display(short_code="FK"),
        credentials=_FakeSource.CREDENTIAL_SCHEMA,
        load_source=lambda: _FakeSource,
        capabilities=capabilities,
        sync=SyncPolicy(stale_secs=600, ratelimit_floor=0),
    )


FAKE_SPEC = _fake_spec(frozenset({Capability.MARK_DONE, Capability.LABELS}))


def test_every_capability_has_verbs() -> None:
    assert set(CAPABILITY_VERBS) == set(Capability)
    assert all(CAPABILITY_VERBS[c] for c in Capability)


def test_no_verb_belongs_to_two_capabilities() -> None:
    verbs = [v for c in Capability for v in CAPABILITY_VERBS[c]]
    assert len(verbs) == len(set(verbs))


def test_every_remote_write_op_has_a_capability() -> None:
    assert ALL_VERBS >= REMOTE_OPS


@pytest.mark.parametrize(
    "protocol", [RemoteSearchableSource, CommentReadableSource, WebhookAcceptingSource]
)
def test_every_capability_protocol_verb_has_a_capability(protocol: type[Any]) -> None:
    assert _protocol_verbs(protocol) <= ALL_VERBS


@pytest.mark.parametrize("spec", lookup.specs(), ids=[s.name for s in lookup.specs()])
def test_builtin_capabilities_match_the_class(spec: ProviderSpec) -> None:
    assert contract_violations(spec, lookup.load_source_class(spec.name)) == []


def test_the_fake_provider_matches_its_spec() -> None:
    assert contract_violations(FAKE_SPEC, FAKE_SPEC.load_source()) == []


def test_a_declared_verb_that_is_missing_is_caught() -> None:
    spec = _fake_spec(FAKE_SPEC.capabilities | {Capability.SET_BODY})
    assert contract_violations(spec, _FakeSource) == ["fake: declares set_body but lacks set_body"]


def test_an_undeclared_verb_is_caught() -> None:
    spec = _fake_spec(frozenset({Capability.MARK_DONE}))
    assert contract_violations(spec, _FakeSource) == [
        "fake: implements add_remote_label without labels",
        "fake: implements remove_remote_label without labels",
    ]


def test_a_sync_verb_is_caught() -> None:
    class Sync(_FakeSource):
        def mark_done(self, *, external_id: str, external_url: str | None) -> None:  # type: ignore[override]
            return None

    assert contract_violations(FAKE_SPEC, Sync) == ["fake: mark_done is not async"]


def test_a_verb_with_other_arguments_is_caught() -> None:
    class Renamed(_FakeSource):
        async def mark_done(self, *, item_id: str, external_url: str | None) -> None:  # type: ignore[override]
            return None

    assert contract_violations(FAKE_SPEC, Renamed) == [
        "fake: mark_done takes other arguments than the protocol"
    ]


def test_the_base_class_webhook_refusal_is_not_a_capability() -> None:
    assert not _implements(_FakeSource, "handle_webhook")


@pytest.mark.parametrize("verb", sorted(REMOTE_WRITES))
def test_each_remote_write_takes_the_item_and_its_declared_argument(verb: str) -> None:
    params = set(inspect.signature(getattr(RemoteWriter, verb)).parameters) - {"self"}
    argument = REMOTE_WRITES[verb].argument
    assert params == {"external_id", "external_url"} | ({argument} if argument else set())


def test_every_remote_write_belongs_to_a_capability() -> None:
    assert set(REMOTE_WRITES) <= set(VERB_CAPABILITY)
