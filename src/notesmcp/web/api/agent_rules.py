"""The owner's rules for what agents may change (HTTP-only; the Agents page uses them)."""

from __future__ import annotations

from typing import Annotated

from pydantic import StrictBool
from veloce import APIRouter, Body

from notesmcp.services import agent_rules as service
from notesmcp.web.deps import Agg, needs_scope
from notesmcp.web.schemas import AgentRulesResponse

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("/rules")
async def list_rules(agg: Agg) -> AgentRulesResponse:
    """Each rule with its label and whether it is on."""
    return AgentRulesResponse.model_validate(await service.rule_listing(agg))


@router.post("/rules", dependencies=[needs_scope("admin")])
async def set_rule(
    agg: Agg,
    rule: Annotated[str, Body(embed=True)],
    enabled: Annotated[StrictBool, Body(embed=True)],
) -> AgentRulesResponse:
    """Switch one rule on or off (admin only)."""
    return AgentRulesResponse.model_validate(await service.set_rule(agg, rule, enabled))


__all__ = ["router"]
