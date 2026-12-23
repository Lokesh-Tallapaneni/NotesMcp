"""The streamed export read back as one dict, for tests (the route only ever streams it)."""

from __future__ import annotations

import json
from typing import Any

from notesmcp.aggregator import AggregatorService
from notesmcp.services.export import export_chunks


async def exported(agg: AggregatorService) -> dict[str, Any]:
    """Every chunk the export route would send, parsed as the JSON document they form."""
    parsed: dict[str, Any] = json.loads(b"".join([chunk async for chunk in export_chunks(agg)]))
    return parsed
