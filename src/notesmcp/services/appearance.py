"""The web palette pages are drawn in, chosen in Settings and kept on the server."""

from __future__ import annotations

import logging

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError

logger = logging.getLogger(__name__)

PALETTES = ("graphite", "paper", "console")
DEFAULT_PALETTE = "graphite"
_KEY = "palette"


async def get_palette(agg: AggregatorService) -> dict[str, str]:
    """The saved palette; the default when none is saved."""
    stored = await agg.cache.get_app_setting(_KEY)
    if stored is None:
        return {"palette": DEFAULT_PALETTE}
    if stored not in PALETTES:
        # A palette removed in a later release: pages fall back to the default until one is chosen.
        logger.warning("unknown saved palette", extra={"palette": stored})
        return {"palette": DEFAULT_PALETTE}
    return {"palette": stored}


async def set_palette(agg: AggregatorService, palette: object) -> dict[str, str]:
    """Save one of ``PALETTES``; anything else is refused."""
    if not isinstance(palette, str) or palette not in PALETTES:
        raise ValidationError(field="palette", reason=f"must be one of {', '.join(PALETTES)}")
    await agg.cache.set_app_setting(_KEY, palette)
    return {"palette": palette}
