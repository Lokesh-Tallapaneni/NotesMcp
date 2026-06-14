from notesmcp.core.ports import StorageAdapter


def test_storage_adapter_is_runtime_checkable() -> None:
    class _Fake:
        async def open(self) -> None: ...
        async def close(self) -> None: ...
        async def migrate(self) -> None: ...
        async def sync(self) -> None: ...
        async def backend_info(self): ...  # type: ignore[no-untyped-def]
        async def schema_versions(self): ...  # type: ignore[no-untyped-def]
        async def get_item(self, item_id): ...  # type: ignore[no-untyped-def]
        async def create_item(self, item): ...  # type: ignore[no-untyped-def]
        async def update_item(self, item): ...  # type: ignore[no-untyped-def]
        async def archive_item(self, item_id): ...  # type: ignore[no-untyped-def]
        async def find_items(self, query): ...  # type: ignore[no-untyped-def]
        async def get_project(self, project_id): ...  # type: ignore[no-untyped-def]
        async def create_project(self, project): ...  # type: ignore[no-untyped-def]
        async def update_project(self, project): ...  # type: ignore[no-untyped-def]
        async def archive_project(self, project_id): ...  # type: ignore[no-untyped-def]
        async def list_projects(self, include_archived=False): ...  # type: ignore[no-untyped-def]
        async def get_or_create_tag(self, name): ...  # type: ignore[no-untyped-def]
        async def list_tags(self): ...  # type: ignore[no-untyped-def]
        async def add_dependency(self, blocker, blocked): ...  # type: ignore[no-untyped-def]
        async def remove_dependency(self, blocker, blocked): ...  # type: ignore[no-untyped-def]
        async def list_blockers(self, item_id): ...  # type: ignore[no-untyped-def]
        async def list_blocked_by_item(self, item_id): ...  # type: ignore[no-untyped-def]
        async def search(self, text, limit=50): ...  # type: ignore[no-untyped-def]

    assert isinstance(_Fake(), StorageAdapter)
