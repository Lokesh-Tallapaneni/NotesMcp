"""Shared serializers for Item and Project domain objects.

Lives outside both `mcp_server` and `web` so either layer can import without
risking a circular dependency.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from notesmcp.core.models import Item, Project


def serialize_project(p: Project) -> dict[str, Any]:
    d = asdict(p)
    d["created_at"] = p.created_at.isoformat()
    d["updated_at"] = p.updated_at.isoformat()
    return d


def serialize_item(item: Item) -> dict[str, Any]:
    d = asdict(item)
    d["tag_ids"] = sorted(d["tag_ids"])  # frozenset -> list
    for k in ("created_at", "updated_at", "done_at", "due_at", "snoozed_until"):
        v = d.get(k)
        if isinstance(v, datetime):
            d[k] = v.isoformat()
    return d


__all__ = ["serialize_item", "serialize_project"]
