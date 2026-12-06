"""Notion's own settings: which database columns hold the relations."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class NotionSettings(BaseModel):
    """Read from ``NOTESMCP_NOTION_<FIELD>`` (or ``notion_<field>`` in config.toml)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # Relation columns for hierarchy and dependencies; None finds them by their usual names.
    parent_property: str | None = None
    blocked_by_property: str | None = None
    blocking_property: str | None = None


__all__ = ["NotionSettings"]
