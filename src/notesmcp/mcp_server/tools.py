from __future__ import annotations

import logging

from notesmcp.aggregator.service import AggregatorService
from notesmcp.core.services import ItemService

# Either service satisfies the surface that operations and dual-exposed routes use.
WriteService = ItemService | AggregatorService

logger = logging.getLogger(__name__)
