from pathlib import Path

import pytest

from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.bootstrap import build_service
from notesmcp.config import Settings


async def test_build_service_with_sqlite(tmp_path: Path) -> None:
    s = Settings(sqlite_path=tmp_path / "notes.db")
    svc = await build_service(s)
    item = await svc.add_item(title="hi")
    assert item.title == "hi"


async def test_unknown_backend_raises(tmp_path: Path) -> None:
    s = Settings(sqlite_path=tmp_path / "notes.db")
    object.__setattr__(s, "storage_backend", "unknown")
    from notesmcp.core.errors import ConfigError

    with pytest.raises(ConfigError):
        await build_service(s)


@pytest.mark.skip(
    reason=(
        "PostgresAdapter is not yet wired into the aggregator UnifiedCache; "
        "storage_backend='postgres' currently maps to the 'local' source. "
        "Re-enable once a postgres-backed UnifiedCache (or a dedicated source) lands."
    ),
)
async def test_build_service_with_postgres(postgres_container) -> None:
    raw_url = postgres_container.get_connection_url()
    url = raw_url.replace("postgresql+psycopg2://", "postgresql://")
    s = Settings(storage_backend="postgres", postgres_url=url)
    svc = await build_service(s)
    try:
        item = await svc.add_item(title="hi")
        assert item.title == "hi"
        assert isinstance(svc._adapter, PostgresAdapter)
    finally:
        await svc._adapter.close()
