"""The owner's rules for what agents may change (HTTP-only; the Agents page uses them)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.security.scope import require_scope
from notesmcp.services import agent_rules as service
from notesmcp.web.deps import get_aggregator

router = APIRouter(prefix="/agents", tags=["agents"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


@router.get("/rules")
async def list_rules(agg: _Agg) -> dict[str, Any]:
    """Each rule with its label and whether it is on."""
    return await service.rule_listing(agg)


@router.post("/rules")
async def set_rule(
    agg: _Agg,
    rule: Annotated[str, Body(embed=True)],
    enabled: Annotated[bool, Body(embed=True)],
) -> dict[str, Any]:
    """Switch one rule on or off (admin only)."""
    require_scope("admin")
    return await service.set_rule(agg, rule, enabled)


__all__ = ["router"]
