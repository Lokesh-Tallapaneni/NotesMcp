from notesmcp.core.ports import StorageAdapter


def test_storage_adapter_is_runtime_checkable() -> None:
    # Protocol with @runtime_checkable so isinstance() works against fakes/mocks.
    class _Fake:
        def open(self) -> None: ...
        def close(self) -> None: ...
        def migrate(self) -> None: ...
        def get_item(self, item_id): ...  # type: ignore[no-untyped-def]
        def create_item(self, item): ...  # type: ignore[no-untyped-def]
        def update_item(self, item): ...  # type: ignore[no-untyped-def]
        def archive_item(self, item_id): ...  # type: ignore[no-untyped-def]
        def find_items(self, query): ...  # type: ignore[no-untyped-def]
        def get_project(self, project_id): ...  # type: ignore[no-untyped-def]
        def create_project(self, project): ...  # type: ignore[no-untyped-def]
        def update_project(self, project): ...  # type: ignore[no-untyped-def]
        def archive_project(self, project_id): ...  # type: ignore[no-untyped-def]
        def list_projects(self, include_archived=False): ...  # type: ignore[no-untyped-def]
        def get_or_create_tag(self, name): ...  # type: ignore[no-untyped-def]
        def list_tags(self): ...  # type: ignore[no-untyped-def]
        def add_dependency(self, blocker, blocked): ...  # type: ignore[no-untyped-def]
        def remove_dependency(self, blocker, blocked): ...  # type: ignore[no-untyped-def]
        def list_blockers(self, item_id): ...  # type: ignore[no-untyped-def]
        def list_blocked_by_item(self, item_id): ...  # type: ignore[no-untyped-def]
        def search(self, text, limit=50): ...  # type: ignore[no-untyped-def]

    assert isinstance(_Fake(), StorageAdapter)
