"""How far each source has synced: paging checkpoints and the last outcome."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from notesmcp.cache._protocols import writes

if TYPE_CHECKING:
    from notesmcp.cache._protocols import CacheHost
else:
    CacheHost = object

_SYNC_STATE_PREFIX = "source_sync_state:"


class SyncStateMixin(CacheHost):
    """Sync checkpoints and each source's last sync time and error."""

    async def get_sync_checkpoint(self, key: str) -> str | None:
        """How far a source has ingested, or None before its first run completes a page."""
        db = self._db
        async with db.query("SELECT checkpoint FROM sync_checkpoints WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return str(row["checkpoint"]) if row else None

    @writes
    async def set_sync_checkpoint(self, key: str, checkpoint: str) -> None:
        db = self._db
        await db.execute(
            "INSERT INTO sync_checkpoints (key, checkpoint, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET checkpoint = excluded.checkpoint, "
            "updated_at = excluded.updated_at",
            (key, checkpoint, datetime.now(UTC).isoformat()),
        )

    @writes
    async def clear_sync_checkpoints(self, source: str) -> None:
        """Forget progress for ``source`` (and its per-repo keys) so the next sync is a full one."""
        db = self._db
        await db.execute(
            "DELETE FROM sync_checkpoints WHERE key = ? OR key LIKE ?", (source, f"{source}:%")
        )

    async def get_source_sync_state(self, source: str) -> tuple[datetime | None, str | None]:
        """The last successful sync time and last error recorded for ``source``."""
        db = self._db
        async with db.query(
            "SELECT value FROM app_settings WHERE key = ?", (_SYNC_STATE_PREFIX + source,)
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return None, None
        state = json.loads(row["value"])
        last = state.get("last_sync_at")
        return (datetime.fromisoformat(last) if last else None), state.get("last_error")

    @writes
    async def set_source_sync_state(
        self, source: str, *, last_sync_at: datetime | None, last_error: str | None
    ) -> None:
        """Persist a source's sync outcome so it survives a restart."""
        db = self._db
        value = json.dumps(
            {
                "last_sync_at": last_sync_at.isoformat() if last_sync_at else None,
                "last_error": last_error,
            }
        )
        await db.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value, "
            "updated_at = excluded.updated_at",
            (_SYNC_STATE_PREFIX + source, value, datetime.now(UTC).isoformat()),
        )
