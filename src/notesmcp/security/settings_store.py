from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from notesmcp.cache.unified import UnifiedCache


@dataclass(frozen=True, slots=True)
class AppSettings:
    allowed_origins: tuple[str, ...] = field(default=())
    allowed_ips: tuple[str, ...] = field(default=())
    require_master_key_for_dashboard: bool = False
    trust_proxy_headers: bool = False
    updated_at: str | None = None


class AppSettingsStore:
    """Process-cached read-through store for app-level security settings."""

    def __init__(self, *, cache: UnifiedCache) -> None:
        self._cache = cache
        self._snapshot: AppSettings | None = None

    async def snapshot(self) -> AppSettings:
        if self._snapshot is None:
            self._snapshot = await self._read()
        return self._snapshot

    async def save(self, s: AppSettings) -> None:
        now = datetime.now(UTC).isoformat()
        async with self._cache.connect() as conn:
            await conn.execute("DELETE FROM app_settings")
            await conn.executemany(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, ?)",
                [
                    ("allowed_origins", ",".join(s.allowed_origins), now),
                    ("allowed_ips", ",".join(s.allowed_ips), now),
                    (
                        "require_master_key_for_dashboard",
                        "1" if s.require_master_key_for_dashboard else "0",
                        now,
                    ),
                    (
                        "trust_proxy_headers",
                        "1" if s.trust_proxy_headers else "0",
                        now,
                    ),
                ],
            )
        self._snapshot = None

    async def _read(self) -> AppSettings:
        async with (
            self._cache.connect() as conn,
            conn.execute("SELECT key, value, updated_at FROM app_settings") as cur,
        ):
            rows = await cur.fetchall()
        values: dict[str, tuple[str, str]] = {row[0]: (row[1], row[2]) for row in rows}
        updated_at = max((ts for (_v, ts) in values.values()), default=None)
        return AppSettings(
            allowed_origins=tuple(
                s for s in values.get("allowed_origins", ("", ""))[0].split(",") if s
            ),
            allowed_ips=tuple(s for s in values.get("allowed_ips", ("", ""))[0].split(",") if s),
            require_master_key_for_dashboard=values.get(
                "require_master_key_for_dashboard", ("0", "")
            )[0]
            == "1",
            trust_proxy_headers=values.get("trust_proxy_headers", ("0", ""))[0] == "1",
            updated_at=updated_at,
        )


__all__ = ["AppSettings", "AppSettingsStore"]
