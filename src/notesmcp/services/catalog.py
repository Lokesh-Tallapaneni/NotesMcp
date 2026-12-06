"""What a page or client knows about providers: names, short codes and the source states."""

from __future__ import annotations

import json
from typing import Any

from notesmcp.aggregator.provider import SOURCE_STATES
from notesmcp.registry import lookup


def source_catalog() -> dict[str, Any]:
    """Every registered provider as pages show it, and every state a source can report."""
    return {
        "providers": [
            {
                "name": entry.name,
                "title": entry.title,
                "short_code": entry.short_code,
                "hide_ref": entry.hide_ref,
                "capabilities": list(entry.capabilities),
                "family": lookup.get(entry.name).family,
            }
            for entry in lookup.catalog()
        ],
        "states": list(SOURCE_STATES),
    }


def source_catalog_json() -> str:
    """The catalog as compact JSON, for the shell's ``source-catalog`` meta element."""
    return json.dumps(source_catalog(), separators=(",", ":"))


__all__ = ["source_catalog", "source_catalog_json"]
