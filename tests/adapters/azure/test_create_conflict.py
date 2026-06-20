"""Regression: cache `IntegrityError` surfaces as `ConflictError`.

Mirrors the github expectation. Pre-fix `_Cache.upsert_item` leaked
`sqlite3.IntegrityError` directly to azure callers, violating the
adapter-layer translation rule in CLAUDE.md. Translation now lives on
`PerBackendSqliteCache` so every subclass benefits without per-adapter
try/except.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from notesmcp.adapters.azure.cache import _Cache
from notesmcp.core.errors import ConflictError

pytestmark = pytest.mark.asyncio


_NOW = "2026-05-20T10:00:00+00:00"


def _item_row(item_id: str, project_id: str | None) -> dict[str, object]:
    return {
        "id": item_id,
        "az_id": 1,
        "title": "t",
        "body": "",
        "state": "To Do",
        "done": 0,
        "closed_at": None,
        "due_at": None,
        "snoozed_until": None,
        "project_id": project_id,
        "created_at": _NOW,
        "updated_at": _NOW,
        "archived": 0,
    }


async def test_upsert_item_unknown_project_id_raises_conflict_error(
    tmp_path: Path,
) -> None:
    """A foreign-key violation in `upsert_item` must surface as `ConflictError`."""
    cache = _Cache(path=tmp_path / "az.db")
    await cache.open()
    try:
        await cache.migrate()
        with pytest.raises(ConflictError) as exc:
            await cache.upsert_item(_item_row("i1", project_id="does-not-exist"))
        assert "azure" in str(exc.value)
        assert "item" in str(exc.value)
    finally:
        await cache.close()
