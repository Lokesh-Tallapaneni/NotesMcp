"""The owner's rules for what agents may change (HTTP-only; the Agents page uses them)."""

from __future__ import annotations

from typing import Annotated, Any

from veloce import APIRouter, Body, Depends

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import RULES, rule_values
from notesmcp.core.errors import ValidationError
from notesmcp.security.scope import require_scope
from notesmcp.web.deps import get_aggregator

router = APIRouter(tags=["agents"])

_Agg = Annotated[AggregatorService, Depends(get_aggregator)]


async def _listing(agg: AggregatorService) -> dict[str, Any]:
    values = await rule_values(agg.cache)
    return {
        "rules": [
            {"rule": name, "label": label, "enabled": values[name]}
            for name, (_, label) in RULES.items()
        ]
    }


@router.get("/api/agent-rules")
async def list_rules(agg: _Agg) -> dict[str, Any]:
    """Each rule with its label and whether it is on."""
    return await _listing(agg)


@router.post("/api/agent-rules")
async def set_rule(
    agg: _Agg,
    rule: Annotated[str, Body(embed=True)],
    enabled: Annotated[bool, Body(embed=True)],
) -> dict[str, Any]:
    """Switch one rule on or off (admin only)."""
    require_scope("admin")
    if rule not in RULES:
        raise ValidationError(
            field="rule", reason=f"unknown rule; choose one of {', '.join(RULES)}"
        )
    await agg.cache.set_agent_rule(rule, enabled)
    return await _listing(agg)


__all__ = ["router"]
