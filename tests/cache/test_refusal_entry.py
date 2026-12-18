"""A refused write's change-log entry is built in one place, whichever caller logs it."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import notesmcp
from notesmcp.aggregator import agent_rules, writes
from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.errors import HeldByRuleError
from notesmcp.security.scope import Actor, ScopeError, acting_as, is_agent
from notesmcp.services import changes
from tests.web.conftest import _build_aggregator

SRC = Path(notesmcp.__file__).resolve().parent
AGENT = Actor(prefix="nm_abc", label="ci-agent", scope="read")
_ROW_FIELDS = ("item_id", "op", "actor_prefix", "actor_label", "request_id", "by_agent", "diff")

Caller = Callable[[AggregatorService, str], Awaitable[None]]


@pytest.fixture
async def agg() -> AsyncIterator[AggregatorService]:
    svc = await _build_aggregator()
    yield svc
    await svc.cache.close()


def _as(actor: Actor) -> dict[str, Any]:
    return {"actor_prefix": actor.prefix, "actor_label": actor.label, "by_agent": is_agent(actor)}


async def _via_web(agg: AggregatorService, item_id: str) -> None:
    await changes.record_refused_write(
        agg, item_id=item_id, op="update_item", needed="write", actor=AGENT, request_id=None
    )


async def _via_scope_gate(agg: AggregatorService, item_id: str) -> None:
    refusal = ScopeError(needed="write", actual="read", actor=AGENT)
    await writes._record_refusal(
        SimpleNamespace(_cache=agg.cache),  # type: ignore[arg-type]
        "update_item",
        (),
        {"item_id": item_id},
        refusal,
    )
    assert refusal.logged is True


async def _via_agent_rule(agg: AggregatorService, item_id: str) -> None:
    with acting_as(AGENT), pytest.raises(HeldByRuleError):
        await agent_rules.guard(
            agg.cache, "update_item", item_id=item_id, synced=True, is_note=False
        )


async def _row(agg: AggregatorService, item_id: str) -> dict[str, Any]:
    refused = [
        r for r in await agg.cache.list_changes(item_id=item_id) if r["op"].startswith("refused:")
    ]
    assert len(refused) == 1
    return {k: refused[0][k] for k in _ROW_FIELDS}


@pytest.mark.parametrize(
    ("caller", "needed"),
    [(_via_web, "write"), (_via_scope_gate, "write"), (_via_agent_rule, "rule")],
)
async def test_every_caller_writes_the_same_entry(
    agg: AggregatorService, caller: Caller, needed: str
) -> None:
    item_id = str((await agg.add_item(title="T", is_task=True)).id)
    await caller(agg, item_id)
    assert await _row(agg, item_id) == {
        "item_id": item_id,
        "op": f"refused:update_item:{needed}",
        "actor_prefix": "nm_abc",
        "actor_label": "ci-agent",
        "request_id": None,
        "by_agent": 1,
        "diff": None,
    }


async def test_a_refusal_on_an_unknown_item_is_not_logged(agg: AggregatorService) -> None:
    logged = await agg.cache.record_refusal(
        item_id="no-such-item", op="update_item", needed="write", **_as(AGENT), request_id="r1"
    )
    assert logged is False
    assert await agg.cache.list_changes(item_id="no-such-item") == []


async def test_a_rule_refusal_is_logged_for_the_id_it_is_given(agg: AggregatorService) -> None:
    logged = await agg.cache.record_refusal(
        item_id="new",
        op="add_item",
        needed="rule",
        **_as(AGENT),
        request_id="r1",
        require_item=False,
    )
    assert logged is True
    (row,) = await agg.cache.list_changes(item_id="new")
    assert row["op"] == "refused:add_item:rule" and row["request_id"] == "r1"


async def test_a_person_key_refusal_is_not_marked_as_an_agent(agg: AggregatorService) -> None:
    item_id = str((await agg.add_item(title="T", is_task=True)).id)
    person = Actor(prefix="nm_p", label="phone", scope="read", kind="person")
    await agg.cache.record_refusal(
        item_id=item_id, op="update_item", needed="write", **_as(person), request_id=None
    )
    rows = await agg.cache.list_changes(item_id=item_id)
    (row,) = [r for r in rows if r["actor_prefix"] == "nm_p"]
    assert row["by_agent"] == 0


def test_only_the_change_log_builds_a_refused_op() -> None:
    builds = re.compile(r"""f["']refused:\{""")
    offenders = [
        f.relative_to(SRC).as_posix()
        for f in sorted(SRC.rglob("*.py"))
        if builds.search(f.read_text(encoding="utf-8"))
    ]
    assert offenders == ["cache/_changes.py"]
