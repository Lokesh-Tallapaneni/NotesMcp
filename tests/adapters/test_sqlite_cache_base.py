"""Tests for the shared SqliteCacheBase open/migrate/schema_versions surface."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import pytest

from notesmcp.adapters._sqlite_cache import SqliteCacheBase
from notesmcp.adapters.azure.cache import _Cache as AzCache
from notesmcp.adapters.blob.cache import _Cache as BlobCache
from notesmcp.adapters.github.cache import _Cache as GhCache
from notesmcp.adapters.notion.cache import _Cache as NtCache
from notesmcp.adapters.todoist.cache import _Cache as TdCache
from notesmcp.core.errors import AdapterError

pytestmark = pytest.mark.asyncio


def _write_migration(dir_path: Path, version: int, sql: str) -> None:
    dir_path.mkdir(parents=True, exist_ok=True)
    (dir_path / f"{version:04d}_test.sql").write_text(sql, encoding="utf-8")


def _make_subclass(migrations_dir: Path, backend: str = "fakebackend") -> type[SqliteCacheBase]:
    class _TestCache(SqliteCacheBase):
        _BACKEND: ClassVar[str] = backend
        _MIGRATIONS_DIR: ClassVar[Path] = migrations_dir

    return _TestCache


async def test_migrate_empty_dir_creates_schema_version_table(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == []
    finally:
        await cache.close()


async def test_migrate_idempotent_when_run_twice_applies_each_version_once(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER PRIMARY KEY);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER PRIMARY KEY);")
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2]
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2]
    finally:
        await cache.close()


async def test_require_conn_raises_AdapterError_when_closed_with_backend_name(
    tmp_path: Path,
) -> None:
    migrations = tmp_path / "migrations"
    migrations.mkdir()
    cache = _make_subclass(migrations, backend="custombackend")(path=tmp_path / "db.sqlite")
    with pytest.raises(AdapterError) as exc:
        cache._require_conn()
    assert "custombackend" in str(exc.value)
    assert "cache not opened" in str(exc.value)


async def test_schema_versions_returns_sorted_applied_versions(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 3, "CREATE TABLE t3 (id INTEGER);")
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "CREATE TABLE t2 (id INTEGER);")
    cache = _make_subclass(migrations)(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert await cache.schema_versions() == [1, 2, 3]
    finally:
        await cache.close()


async def test_subclass_BACKEND_propagates_into_AdapterError_message(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "this is not valid sql;;;")
    cache = _make_subclass(migrations, backend="my_backend")(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        with pytest.raises(AdapterError) as exc:
            await cache.migrate()
        assert "my_backend" in str(exc.value)
        assert "migration 1 failed" in str(exc.value)
    finally:
        await cache.close()


_NOW = "2026-01-01T00:00:00+00:00"


@dataclass(frozen=True)
class _Backend:
    name: str
    cache_cls: type[Any]
    done_dialect: str  # "bool" or "state"

    def make_item(
        self,
        id: str,
        *,
        done: bool = False,
        title: str = "T",
        project_id: str | None = None,
        archived: int = 0,
    ) -> dict[str, Any]:
        common = dict(
            id=id,
            title=title,
            body="",
            closed_at=None,
            due_at=None,
            snoozed_until=None,
            project_id=project_id,
            created_at=_NOW,
            updated_at=_NOW,
            archived=archived,
        )
        if self.name == "azure":
            return {
                **common,
                "az_id": hash(id) & 0xFFFF,
                "state": "Closed" if done else "Active",
                "done": int(done),
            }
        if self.name == "github":
            return {
                **common,
                "gh_number": hash(id) & 0xFFFF,
                "state": "closed" if done else "open",
                "etag": None,
            }
        if self.name == "notion":
            common.pop("closed_at")
            return {
                **common,
                "nt_id": id,
                "done": int(done),
                "done_at": None,
            }
        if self.name == "todoist":
            return {
                **common,
                "td_id": id,
                "state": "closed" if done else "open",
                "priority": 1,
            }
        if self.name == "blob":
            common.pop("closed_at")
            return {
                **common,
                "is_task": 1,
                "done": int(done),
                "done_at": None,
            }
        raise AssertionError(self.name)

    def make_project(self, id: str, *, parent_id: str | None = None) -> dict[str, Any]:
        common = dict(
            id=id,
            name=id,
            parent_id=parent_id,
            archived=0,
            created_at=_NOW,
            updated_at=_NOW,
        )
        if self.name == "azure":
            return {**common, "az_node_id": hash(id) & 0xFFFF, "az_path": f"P\\{id}"}
        if self.name == "github":
            return {**common, "gh_milestone_id": hash(id) & 0xFFFF}
        if self.name == "todoist":
            return {**common, "td_id": id}
        return common  # notion, blob


_BACKENDS = [
    _Backend("azure", AzCache, "bool"),
    _Backend("github", GhCache, "state"),
    _Backend("notion", NtCache, "bool"),
    _Backend("todoist", TdCache, "state"),
    _Backend("blob", BlobCache, "bool"),
]


def _ids(backends: list[_Backend]) -> list[str]:
    return [b.name for b in backends]


async def _open_backend(backend: _Backend, tmp_path: Path) -> Any:
    cache = backend.cache_cls(path=tmp_path / f"{backend.name}.db")
    await cache.open()
    await cache.migrate()
    return cache


async def _insert_item(backend: _Backend, cache: Any, row: dict[str, Any]) -> None:
    if backend.name == "blob":
        await cache.create_item(row)  # type: ignore[attr-defined]
    else:
        await cache.upsert_item(row)  # type: ignore[attr-defined]


async def _insert_project(backend: _Backend, cache: Any, row: dict[str, Any]) -> None:
    if backend.name == "blob":
        await cache.create_project(row)  # type: ignore[attr-defined]
    else:
        await cache.upsert_project(row)  # type: ignore[attr-defined]


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_find_item_rows_filters_by_project_id(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_project(backend, cache, backend.make_project("p1"))
        await _insert_project(backend, cache, backend.make_project("p2"))
        await _insert_item(backend, cache, backend.make_item("a", project_id="p1"))
        await _insert_item(backend, cache, backend.make_item("b", project_id="p2"))
        rows = await cache.find_item_rows(project_id="p1")
        assert {r["id"] for r in rows} == {"a"}
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_find_item_rows_done_filter_uses_correct_dialect(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("open1", done=False))
        await _insert_item(backend, cache, backend.make_item("done1", done=True))
        opens = await cache.find_item_rows(done=False)
        dones = await cache.find_item_rows(done=True)
        assert {r["id"] for r in opens} == {"open1"}
        assert {r["id"] for r in dones} == {"done1"}
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_find_item_rows_ready_only_excludes_items_with_open_blocker(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("blocker", done=False))
        await _insert_item(backend, cache, backend.make_item("blocked"))
        await _insert_item(backend, cache, backend.make_item("free"))
        await cache.add_dependency("blocker", "blocked")
        rows = await cache.find_item_rows(ready_only=True)
        ids = {r["id"] for r in rows}
        assert "blocked" not in ids
        assert {"free", "blocker"}.issubset(ids)
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_find_item_rows_tag_ids_AND_match(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("both"))
        await _insert_item(backend, cache, backend.make_item("one"))
        await _insert_item(backend, cache, backend.make_item("none"))
        # set tags directly via conn
        conn = cache._require_conn()
        prefix = backend.cache_cls._TABLE_PREFIX
        if backend.name == "todoist":
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, td_id, name) VALUES('t1', 't1', 't1')",
            )
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, td_id, name) VALUES('t2', 't2', 't2')",
            )
        elif backend.name == "github":
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, gh_label_id, name) VALUES('t1', 1, 't1')",
            )
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, gh_label_id, name) VALUES('t2', 2, 't2')",
            )
        else:
            await conn.execute(f"INSERT INTO {prefix}_tags(id, name) VALUES('t1', 't1')")
            await conn.execute(f"INSERT INTO {prefix}_tags(id, name) VALUES('t2', 't2')")
        await cache.set_item_tag_ids("both", {"t1", "t2"})  # type: ignore[attr-defined]
        await cache.set_item_tag_ids("one", {"t1"})  # type: ignore[attr-defined]
        rows = await cache.find_item_rows(tag_ids=frozenset({"t1", "t2"}))
        assert {r["id"] for r in rows} == {"both"}
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_find_item_rows_include_archived(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("live"))
        await _insert_item(backend, cache, backend.make_item("dead", archived=1))
        assert {r["id"] for r in await cache.find_item_rows()} == {"live"}
        assert {r["id"] for r in await cache.find_item_rows(include_archived=True)} == {
            "live",
            "dead",
        }
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
@pytest.mark.parametrize("order_by", ["created", "updated", "due", "title"])
async def test_find_item_rows_order_by_each_OrderBy_value(
    tmp_path: Path, backend: _Backend, order_by: str
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("a"))
        rows = await cache.find_item_rows(order_by=order_by)
        assert [r["id"] for r in rows] == ["a"]
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_has_dep_cycle_self_edge(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        # Self-edge: asking has_dep_cycle("a", "a") means "would adding a->a create
        # a cycle starting from a". The walk starts at blocked="a" and immediately
        # matches blocker="a", so True.
        assert await cache.has_dep_cycle("a", "a") is True
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_has_dep_cycle_three_node_cycle(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        for n in ("a", "b", "c"):
            await _insert_item(backend, cache, backend.make_item(n))
        # a->b, b->c already; asking c->a (would close the cycle)
        await cache.add_dependency("a", "b")
        await cache.add_dependency("b", "c")
        assert await cache.has_dep_cycle("c", "a") is True
        assert await cache.has_dep_cycle("a", "c") is False
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_has_project_ancestor_cycle_self(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_project(backend, cache, backend.make_project("p1"))
        # candidate_parent == project_id is the trivial self-cycle
        assert await cache.has_project_ancestor_cycle("p1", "p1") is True
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_has_project_ancestor_cycle_chain(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        # chain: root <- mid <- leaf; would moving root under leaf cycle?
        await _insert_project(backend, cache, backend.make_project("root"))
        await _insert_project(backend, cache, backend.make_project("mid", parent_id="root"))
        await _insert_project(backend, cache, backend.make_project("leaf", parent_id="mid"))
        assert await cache.has_project_ancestor_cycle("root", "leaf") is True
        assert await cache.has_project_ancestor_cycle("leaf", "root") is False
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_count_items_excludes_archived_by_default(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("live"))
        await _insert_item(backend, cache, backend.make_item("dead", archived=1))
        assert await cache.count_items() == 1
        assert await cache.count_items(include_archived=True) == 2
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_count_items_excludes_snoozed_by_default(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        future = "2099-01-01T00:00:00+00:00"
        live = backend.make_item("live")
        snoozed = backend.make_item("snoozed")
        snoozed["snoozed_until"] = future
        await _insert_item(backend, cache, live)
        await _insert_item(backend, cache, snoozed)
        assert await cache.count_items() == 1
        assert await cache.count_items(include_snoozed=True) == 2
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_count_projects_excludes_archived_by_default(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        live = backend.make_project("live")
        archived = backend.make_project("dead")
        archived["archived"] = 1
        await _insert_project(backend, cache, live)
        await _insert_project(backend, cache, archived)
        assert await cache.count_projects() == 1
        assert await cache.count_projects(include_archived=True) == 2
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_set_project_archived_flips_flag(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_project(backend, cache, backend.make_project("p1"))
        before = await cache.get_project_row("p1")
        assert before is not None
        assert before["archived"] == 0
        await cache.set_project_archived("p1", True)
        after = await cache.get_project_row("p1")
        assert after is not None
        assert after["archived"] == 1
        # updated_at refreshed
        assert after["updated_at"] != before["updated_at"]
        # And flip back
        await cache.set_project_archived("p1", False)
        reopened = await cache.get_project_row("p1")
        assert reopened is not None
        assert reopened["archived"] == 0
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_set_project_archived_missing_row_is_noop(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        # Absent row: UPDATE matches zero rows; call must succeed silently.
        await cache.set_project_archived("does-not-exist", True)
        assert await cache.get_project_row("does-not-exist") is None
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_count_tags_counts_every_row(tmp_path: Path, backend: _Backend) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        assert await cache.count_tags() == 0
        conn = cache._require_conn()
        prefix = backend.cache_cls._TABLE_PREFIX
        if backend.name == "todoist":
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, td_id, name) VALUES('t1', 't1', 't1')",
            )
        elif backend.name == "github":
            await conn.execute(
                f"INSERT INTO {prefix}_tags(id, gh_label_id, name) VALUES('t1', 1, 't1')",
            )
        else:
            await conn.execute(f"INSERT INTO {prefix}_tags(id, name) VALUES('t1', 't1')")
        assert await cache.count_tags() == 1
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_base_sync_status_returns_skeleton(tmp_path: Path, backend: _Backend) -> None:
    if backend.name == "blob":
        pytest.skip("blob adapter does not use base_sync_status")
    cache = await _open_backend(backend, tmp_path)
    try:
        await _insert_item(backend, cache, backend.make_item("live"))
        await _insert_item(backend, cache, backend.make_item("dead", archived=1))
        await _insert_project(backend, cache, backend.make_project("p1"))
        await cache.set_sync_state("last_sync_at", "2026-06-19T00:00:00+00:00")
        status = await cache.base_sync_status()
        assert status == {
            "last_sync_at": "2026-06-19T00:00:00+00:00",
            "items_cached": 2,
            "projects_cached": 1,
            "tags_cached": 0,
        }
    finally:
        await cache.close()


@pytest.mark.parametrize("backend", _BACKENDS, ids=_ids(_BACKENDS))
async def test_base_sync_status_renames_count_keys(tmp_path: Path, backend: _Backend) -> None:
    if backend.name == "blob":
        pytest.skip("blob adapter does not use base_sync_status")
    cache = await _open_backend(backend, tmp_path)
    try:
        status = await cache.base_sync_status(
            projects_key="milestones_cached", tags_key="labels_cached"
        )
        assert "milestones_cached" in status
        assert "labels_cached" in status
        assert "projects_cached" not in status
        assert "tags_cached" not in status
    finally:
        await cache.close()


@pytest.mark.parametrize(
    "backend", [b for b in _BACKENDS if b.name != "blob"], ids=lambda b: b.name
)
async def test_upsert_item_preserving_local_keeps_local_fields_on_resync(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        snoozed = "2099-01-01T00:00:00+00:00"
        original = backend.make_item("x", archived=0)
        original["snoozed_until"] = snoozed
        await _insert_item(backend, cache, original)
        # Locally archive the item — sets the local-only flag the remote does not own.
        await cache.set_item_archived("x", True)  # type: ignore[attr-defined]
        # Re-sync row: source-of-truth shape with snoozed_until=None, archived=0.
        resync = backend.make_item("x", archived=0)
        assert resync["snoozed_until"] is None
        await cache.upsert_item_preserving_local(resync)
        kept = await cache.get_item_row("x")  # type: ignore[attr-defined]
        assert kept is not None
        local_fields = backend.cache_cls._LOCAL_ONLY_FIELDS
        # snoozed_until is local-only for every per-backend cache that uses the helper.
        assert "snoozed_until" in local_fields
        assert kept["snoozed_until"] == snoozed
        # `archived` is local for azure/github/todoist; notion treats it as remote-owned.
        if "archived" in local_fields:
            assert kept["archived"] == 1
        else:
            assert kept["archived"] == 0
    finally:
        await cache.close()


@pytest.mark.parametrize(
    "backend", [b for b in _BACKENDS if b.name != "blob"], ids=lambda b: b.name
)
async def test_upsert_item_preserving_local_inserts_when_row_absent(
    tmp_path: Path, backend: _Backend
) -> None:
    cache = await _open_backend(backend, tmp_path)
    try:
        row = backend.make_item("new")
        await cache.upsert_item_preserving_local(row)
        kept = await cache.get_item_row("new")  # type: ignore[attr-defined]
        assert kept is not None
        assert kept["id"] == "new"
    finally:
        await cache.close()


async def test_run_migration_sql_hook_is_invoked_per_version(tmp_path: Path) -> None:
    migrations = tmp_path / "migrations"
    _write_migration(migrations, 1, "CREATE TABLE t1 (id INTEGER);")
    _write_migration(migrations, 2, "-- special marker, base would fail on this without hook")
    seen: list[tuple[int, str]] = []

    class _HookedCache(SqliteCacheBase):
        _BACKEND: ClassVar[str] = "hooked"
        _MIGRATIONS_DIR: ClassVar[Path] = migrations

        async def _run_migration_sql(self, version: int, sql: str) -> None:
            seen.append((version, sql))
            if version == 2:
                return
            await super()._run_migration_sql(version, sql)

    cache = _HookedCache(path=tmp_path / "db.sqlite")
    await cache.open()
    try:
        await cache.migrate()
        assert [v for v, _ in seen] == [1, 2]
        assert await cache.schema_versions() == [1, 2]
    finally:
        await cache.close()
