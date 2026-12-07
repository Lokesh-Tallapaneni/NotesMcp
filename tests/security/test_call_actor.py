"""A request's settled caller outlives the gate's block but never overrides an explicit one."""

from __future__ import annotations

import pytest

from notesmcp.security.scope import (
    Actor,
    ScopeError,
    acting_as,
    call_actor_scope,
    current_actor,
    require_scope,
    settle_call_actor,
)

READER = Actor(prefix="nmk_read", label="reader", scope="read")
WRITER = Actor(prefix="nmk_write", label="writer", scope="write")


def test_the_settled_caller_holds_after_the_gate_block_ends() -> None:
    with call_actor_scope():
        settle_call_actor(READER)
        with acting_as(READER):
            pass
        assert current_actor() == READER
        with pytest.raises(ScopeError):
            require_scope("write")


def test_an_explicit_actor_wins_over_the_settled_one() -> None:
    with call_actor_scope():
        settle_call_actor(READER)
        with acting_as(WRITER):
            assert current_actor() == WRITER
        with acting_as(None):
            assert current_actor() is None
            require_scope("admin")


def test_outside_a_request_settling_changes_nothing() -> None:
    settle_call_actor(READER)
    assert current_actor() is None


def test_each_request_starts_with_no_caller() -> None:
    with call_actor_scope():
        settle_call_actor(READER)
    with call_actor_scope():
        assert current_actor() is None
