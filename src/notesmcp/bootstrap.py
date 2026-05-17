from __future__ import annotations

import logging

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.ports import StorageAdapter
from notesmcp.core.services import ItemService

logger = logging.getLogger(__name__)


def build_adapter(settings: Settings) -> StorageAdapter:
    if settings.storage_backend == "sqlite":
        adapter = SQLiteAdapter(path=settings.sqlite_path)
        adapter.open()
        adapter.migrate()
        logger.info("opened sqlite adapter", extra={"path": str(settings.sqlite_path)})
        return adapter
    raise ConfigError(f"unknown storage_backend: {settings.storage_backend!r}")


def build_service(settings: Settings) -> ItemService:
    adapter = build_adapter(settings)
    return ItemService(adapter=adapter)
