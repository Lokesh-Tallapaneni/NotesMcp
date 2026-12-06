from notesmcp.adapters.postgres.adapter import PostgresAdapter


async def test_open_and_close(adapter: PostgresAdapter) -> None:
    versions = await adapter.list_schema_versions()
    assert versions == [1]


async def test_migrate_is_idempotent(adapter: PostgresAdapter) -> None:
    await adapter.migrate()  # second migrate on already-migrated schema
    versions = await adapter.list_schema_versions()
    assert versions == [1]
