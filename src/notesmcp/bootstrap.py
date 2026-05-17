from __future__ import annotations

import logging

from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.core.ports import StorageAdapter
from notesmcp.core.services import ItemService

logger = logging.getLogger(__name__)


async def build_adapter(settings: Settings) -> StorageAdapter:
    if settings.storage_backend == "sqlite":
        adapter: StorageAdapter = SQLiteAdapter(path=settings.sqlite_path)
    else:
        raise ConfigError(f"unknown storage_backend: {settings.storage_backend!r}")
    await adapter.open()
    await adapter.migrate()
    logger.info("opened adapter", extra={"backend": settings.storage_backend})
    return adapter


async def build_service(settings: Settings) -> ItemService:
    adapter = await build_adapter(settings)
    return ItemService(adapter=adapter)
