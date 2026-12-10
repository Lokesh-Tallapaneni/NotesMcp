"""API-key and credential-check operations for the Settings screens."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ValidationError
from notesmcp.credentials.trial import trial_health_check
from notesmcp.providers.contract import HealthCheck
from notesmcp.security import api_keys as ak
from notesmcp.security.actions import ACTION_GROUPS, GROUP_LABELS, expand_groups
from notesmcp.security.scope import KINDS, current_actor, require_person
from notesmcp.security.trust import TrustPolicy
from notesmcp.services._shared import project_path


async def list_keys(agg: AggregatorService) -> list[ak.APIKey]:
    """Every API key, newest first."""
    return await ak.list_keys(agg.cache)


class KeyLimitsView(TypedDict):
    """A key's limits as Settings and the Agents page show them."""

    projects: list[dict[str, str]]  # {project_id, path, access}
    action_groups: list[dict[str, str]] | None  # {key, label, state: all | some | none}
    reach: str  # "Acme > Web (write) · 4 action groups"; empty for a key with no limits


async def mint(
    agg: AggregatorService,
    *,
    label: str,
    scope: str,
    expires_at: datetime | None,
    kind: str = "agent",
    projects: Sequence[tuple[str, str]] = (),
    action_groups: Sequence[str] | None = None,
    known_actions: frozenset[str] | None = None,
) -> ak.MintedKey:
    """Create a key; the returned object carries the one-time token."""
    if not label.strip():
        raise ValidationError(
            field="label", reason="Give the key a label, such as the tool's name."
        )
    if kind not in KINDS:
        raise ValidationError(field="kind", reason="must be agent or person")
    return await ak.mint(
        agg.cache,
        label=label,
        scope=scope,
        expires_at=expires_at,
        kind=kind,
        projects=projects,
        actions=_actions_of(action_groups),
        known_actions=known_actions,
    )


async def set_limits(
    agg: AggregatorService,
    prefix: str,
    *,
    projects: Sequence[tuple[str, str]],
    action_groups: Sequence[str] | None,
    known_actions: frozenset[str] | None = None,
) -> ak.APIKey:
    """Replace a key's projects and action groups; only a person may change what a key reaches."""
    require_person("change a key's projects and actions")
    return await ak.set_fence(
        agg.cache,
        prefix,
        projects=projects,
        actions=_actions_of(action_groups),
        known_actions=known_actions,
    )


async def describe_limits(
    agg: AggregatorService, keys: Sequence[ak.APIKey]
) -> dict[str, KeyLimitsView]:
    """Each key's projects by path and its action groups, keyed by prefix."""
    rows = {str(r["id"]): r for r in await agg.cache.list_project_rows()}
    return {k.prefix: _limits_view(k.projects, k.actions, rows) for k in keys}


async def caller_limits(agg: AggregatorService) -> KeyLimitsView | None:
    """What the calling key is limited to, or None when it reaches everything its scope allows."""
    actor = current_actor()
    if actor is None or (actor.fence is None and actor.actions is None):
        return None
    rows = {str(r["id"]): r for r in await agg.cache.list_project_rows()}
    roots = actor.fence.roots if actor.fence is not None else ()
    return _limits_view(roots, actor.actions, rows)


def _limits_view(
    projects: Iterable[tuple[str, str]],
    actions: Iterable[str] | None,
    rows: dict[str, dict[str, Any]],
) -> KeyLimitsView:
    shown = [
        {"project_id": pid, "path": project_path(pid, rows) or pid, "access": access}
        for pid, access in projects
    ]
    groups = None if actions is None else _group_states(frozenset(actions))
    return {"projects": shown, "action_groups": groups, "reach": _reach(shown, groups)}


def _reach(projects: list[dict[str, str]], groups: list[dict[str, str]] | None) -> str:
    """One line naming what a key reaches, the same on the web and on the phone."""
    parts = [f"{p['path']} ({p['access']})" for p in projects]
    line = ", ".join(parts)
    if groups is not None:
        held = sum(1 for g in groups if g["state"] != "none")
        line += f"{' · ' if line else ''}{held} action group{'' if held == 1 else 's'}"
    return line


FENCE_NOTICE = (
    "Fenced keys don't stop local agents that skip the key. Turn on Require a key for local calls."
)


def fence_notice(keys: Sequence[ak.APIKey]) -> str | None:
    """A warning while a fenced key is live but a local caller may still skip keys altogether."""
    live = any(k.is_fenced and not k.revoked_at and not k.is_expired for k in keys)
    return FENCE_NOTICE if live and not TrustPolicy.from_env().require_auth else None


def _actions_of(groups: Sequence[str] | None) -> list[str] | None:
    if groups is None:
        return None
    try:
        return sorted(expand_groups(groups))
    except KeyError as err:
        raise ValidationError(
            field="action_groups",
            reason=f"unknown group {err.args[0]!r}; one of " + ", ".join(ACTION_GROUPS),
        ) from err


def _group_states(actions: frozenset[str]) -> list[dict[str, str]]:
    """Whether a key holds all, some or none of each group (new tools are not given silently)."""
    states = []
    for key, names in ACTION_GROUPS.items():
        held = len(names & actions)
        state = "all" if held == len(names) else "some" if held else "none"
        states.append({"key": key, "label": GROUP_LABELS[key], "state": state})
    return states


async def revoke(agg: AggregatorService, *, prefix: str) -> bool:
    """Revoke a key by prefix; False when no such key exists.

    An agent key may revoke agent keys only: a person's key (the phone's, say) is the owner's.
    """
    target = next((k for k in await ak.list_keys(agg.cache) if k.prefix == prefix), None)
    if target is not None and target.kind == "person":
        require_person("revoke a person's key")
    return await ak.revoke(agg.cache, prefix=prefix)


async def trial_check(
    agg: AggregatorService, source: str, values: dict[str, str | None]
) -> HealthCheck:
    """Run a source's health check with unsaved credentials."""
    return await trial_health_check(source, values, cache=agg.cache, settings=agg.settings)


def expiry_after(days: int | None) -> datetime | None:
    """When a key minted now with a lifetime of ``days`` expires (None: never)."""
    if days is None:
        return None
    if days < 1:
        raise ValidationError(field="expires_days", reason="must be at least 1")
    return datetime.now(UTC) + timedelta(days=days)
