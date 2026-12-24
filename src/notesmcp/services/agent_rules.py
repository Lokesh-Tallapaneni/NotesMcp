"""The owner's rules for what agents may change."""

from __future__ import annotations

from typing import TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.aggregator.agent_rules import RULES, ensure_may_set_rules, rule_values
from notesmcp.core.errors import NotFoundError


class AgentRule(TypedDict):
    rule: str
    label: str
    enabled: bool


class AgentRules(TypedDict):
    rules: list[AgentRule]


async def rule_listing(agg: AggregatorService) -> AgentRules:
    """Each rule with its label and whether it is on."""
    values = await rule_values(agg.cache)
    return {
        "rules": [
            {"rule": name, "label": label, "enabled": values[name]}
            for name, (_, label) in RULES.items()
        ]
    }


async def set_rule(agg: AggregatorService, rule: str, enabled: bool) -> AgentRules:
    """Switch one rule on or off and return the new listing (a person's key only)."""
    ensure_may_set_rules()
    if rule not in RULES:
        raise NotFoundError(f"rule not found: {rule}; the rules are {', '.join(RULES)}")
    await agg.cache.agents.set_agent_rule(rule, enabled)
    return await rule_listing(agg)
