"""What a provider is given: its own rows, its settings, its credentials, a clock and a logger.

A provider never holds the whole cache or the whole ``Settings``. The aggregator builds one
``ProviderContext`` per provider; its ``store`` reads and writes only rows whose source is that
provider, and its checkpoint keys are kept apart from every other provider's.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping, MutableMapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol
from zoneinfo import ZoneInfo

from notesmcp.core.clock import Clock

if TYPE_CHECKING:
    from pydantic import BaseModel

    from notesmcp.core.models import LinkType


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    """One provider's settings (``Settings.provider``), read from the flat ``<name>_*`` /
    ``<family>_*`` fields."""

    name: str
    request_timeout: float
    stale_secs: int
    ratelimit_floor: int
    cache_path: Path
    sync_max_items_per_run: int
    sync_deadline_secs: float
    # Credential key -> value set outside the saved store (environment, .env, config.toml).
    credentials: Mapping[str, str | None] = field(repr=False)
    # The provider's own settings (``ProviderSpec.load_settings``), or None when it has none.
    own: BaseModel | None = None

    @property
    def token(self) -> str | None:
        return self.credentials.get("token")


class ProviderStore(Protocol):
    """The cache as one provider sees it: only rows whose source is that provider.

    Item ids passed in (``item_id``) must name this provider's items; another provider's id
    raises ``ValidationError``. Checkpoint keys are relative: the store prefixes the name.
    """

    @property
    def name(self) -> str: ...

    async def item_by_external(self, external_id: str) -> dict[str, Any] | None: ...
    async def resolve_remote(self, external_id: str, remote_key: str) -> str | None: ...
    async def set_remote_key(self, item_id: str, remote_key: str) -> None: ...
    async def upsert_item(self, **fields: Any) -> str: ...
    async def find_items(self, **filters: Any) -> list[dict[str, Any]]: ...
    async def count_items(self, **filters: Any) -> int: ...
    async def project_by_external(self, external_id: str) -> dict[str, Any] | None: ...
    async def upsert_project(self, **fields: Any) -> None: ...
    async def list_projects(self) -> list[dict[str, Any]]: ...
    async def upsert_tag(self, name: str) -> str: ...
    async def reconcile_tags(self, item_id: str, tag_ids: set[str]) -> None: ...
    async def set_parent(self, item_id: str, parent_id: str | None) -> bool: ...
    async def replace_dependencies(
        self,
        item_id: str,
        *,
        blocker_ids: frozenset[str] | None,
        blocked_ids: frozenset[str] | None,
    ) -> None: ...
    async def replace_links(
        self, item_id: str, links: frozenset[tuple[str, LinkType]], *, now: datetime
    ) -> None: ...
    async def ensure_placeholder(
        self, external_id: str, *, title: str, external_url: str | None
    ) -> str: ...
    async def remove_missing_upstream(self, present_external_ids: Iterable[str]) -> list[str]: ...
    async def remove_by_external_id(self, external_ids: Iterable[str]) -> list[str]: ...
    async def checkpoint(self, key: str) -> str | None: ...
    async def set_checkpoint(self, key: str, value: str) -> None: ...
    async def clear_checkpoints(self) -> None: ...
    def transaction(self) -> AbstractAsyncContextManager[None]: ...


@dataclass(frozen=True, slots=True)
class ProviderContext:
    """Everything a provider may use; the aggregator builds one per provider."""

    name: str
    store: ProviderStore
    settings: ProviderSettings
    # Resolved by the registry (saved credentials, with the environment winning).
    creds: Mapping[str, str | None] = field(repr=False)
    clock: Clock
    # The zone calendar days are decided in (``NOTESMCP_TIMEZONE``).
    zone: ZoneInfo
    logger: logging.LoggerAdapter[logging.Logger]

    def cred(self, key: str) -> str:
        """A credential's value, '' when unset; required ones were checked before building."""
        return self.creds.get(key) or ""


class _SourceLogger(logging.LoggerAdapter[logging.Logger]):
    # The stock adapter replaces a call's ``extra`` (before 3.13); keep both.
    def process(
        self, msg: Any, kwargs: MutableMapping[str, Any]
    ) -> tuple[Any, MutableMapping[str, Any]]:
        kwargs["extra"] = {**(self.extra or {}), **(kwargs.get("extra") or {})}
        return msg, kwargs


def provider_logger(module: str, name: str) -> logging.LoggerAdapter[logging.Logger]:
    """A logger for ``module`` whose every line carries ``source=name``."""
    return _SourceLogger(logging.getLogger(module), {"source": name})


__all__ = ["ProviderContext", "ProviderSettings", "ProviderStore", "provider_logger"]
