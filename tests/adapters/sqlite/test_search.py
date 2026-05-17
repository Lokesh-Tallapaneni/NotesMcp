from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.core.ids import new_item_id
from notesmcp.core.models import Item


def _now() -> datetime:
    return datetime(2026, 5, 17, 12, 0, tzinfo=UTC)


def _item(**kw: Any) -> Item:
    base: dict[str, Any] = dict(
        id=new_item_id(),
        title="t",
        body="",
        is_task=False,
        done=False,
        done_at=None,
        due_at=None,
        snoozed_until=None,
        project_id=None,
        tag_ids=frozenset(),
        created_at=_now(),
        updated_at=_now(),
        archived=False,
    )
    base.update(kw)
    return Item(**base)


@pytest.fixture
def adapter(tmp_path: Path):
    a = SQLiteAdapter(path=tmp_path / "notes.db")
    a.open()
    a.migrate()
    yield a
    a.close()


def test_search_title(adapter: SQLiteAdapter) -> None:
    adapter.create_item(_item(title="buy groceries"))
    results = adapter.search("groceries")
    assert len(results) == 1


def test_search_body(adapter: SQLiteAdapter) -> None:
    adapter.create_item(_item(title="t", body="quarterly review notes"))
    assert len(adapter.search("quarterly")) == 1


def test_search_excludes_archived(adapter: SQLiteAdapter) -> None:
    adapter.create_item(_item(title="hidden", archived=True))
    assert adapter.search("hidden") == []


def test_search_reflects_updates(adapter: SQLiteAdapter) -> None:
    from dataclasses import replace

    it = _item(title="alpha")
    adapter.create_item(it)
    updated = replace(it, title="beta", updated_at=_now())
    adapter.update_item(updated)
    assert adapter.search("alpha") == []
    assert len(adapter.search("beta")) == 1
