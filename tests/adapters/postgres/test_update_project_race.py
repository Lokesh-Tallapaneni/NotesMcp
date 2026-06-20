import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.core.errors import CycleError
from notesmcp.core.ids import new_project_id
from notesmcp.core.models import Project


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _project(**kw: Any) -> Project:
    base: dict[str, Any] = dict(
        id=new_project_id(),
        name="p",
        parent_id=None,
        archived=False,
        created_at=_now(),
        updated_at=_now(),
    )
    base.update(kw)
    return Project(**base)


async def test_concurrent_update_project_cannot_create_cycle(adapter: PostgresAdapter) -> None:
    """Two concurrent reparent operations cannot leave the projects table in a cycle.

    a <- b (a is parent of b). Concurrently:
      task_x: make a's parent = b
      task_y: make b's parent = a (already the case but re-affirm)

    With the cycle check + UPDATE wrapped in one transaction holding FOR UPDATE
    locks on every ancestor row walked, the two transactions serialize: whichever
    commits first wins; the other observes the new state and either raises
    CycleError or succeeds with a non-cyclical result. The table must never end
    up with a -> b -> a.
    """
    a = _project(name="A")
    b = _project(name="B", parent_id=a.id)
    await adapter.create_project(a)
    await adapter.create_project(b)

    a_reparented = Project(
        id=a.id,
        name=a.name,
        parent_id=b.id,  # would create cycle a -> b -> a
        archived=False,
        created_at=a.created_at,
        updated_at=_now(),
    )
    b_reparented = Project(
        id=b.id,
        name=b.name,
        parent_id=a.id,  # idempotent vs. current state
        archived=False,
        created_at=b.created_at,
        updated_at=_now(),
    )

    results = await asyncio.gather(
        adapter.update_project(a_reparented),
        adapter.update_project(b_reparented),
        return_exceptions=True,
    )

    # At least one of the two must have been rejected as a CycleError, because
    # the only non-cyclical reachable state from the start is a <- b unchanged.
    # If both succeeded we'd have a cycle on disk.
    cycle_errors = [r for r in results if isinstance(r, CycleError)]
    assert len(cycle_errors) >= 1, f"expected at least one CycleError, got {results}"

    # Verify the final state is acyclic by walking from both projects.
    fa = await adapter.get_project(a.id)
    fb = await adapter.get_project(b.id)
    chain: list[str | None] = []
    seen: set[str] = set()
    cursor = fa.parent_id
    by_id = {a.id: fa, b.id: fb}
    while cursor is not None:
        assert cursor not in seen, "cycle detected after concurrent updates"
        seen.add(cursor)
        chain.append(cursor)
        nxt = by_id.get(cursor)
        cursor = nxt.parent_id if nxt is not None else None


async def test_update_project_self_parent_rejected(adapter: PostgresAdapter) -> None:
    """A project cannot become its own parent even under the new transactional path."""
    p = _project(name="P")
    await adapter.create_project(p)
    cycled = Project(
        id=p.id,
        name=p.name,
        parent_id=p.id,
        archived=False,
        created_at=p.created_at,
        updated_at=_now(),
    )
    with pytest.raises(CycleError):
        await adapter.update_project(cycled)
