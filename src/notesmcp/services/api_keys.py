"""API-key and credential-check operations for the Settings screens."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, TypedDict

from notesmcp.aggregator import AggregatorService
from notesmcp.core.errors import ConflictError, ValidationError
from notesmcp.credentials.trial import trial_health_check
from notesmcp.providers.contract import HealthCheck
from notesmcp.security import api_keys as ak
from notesmcp.security.actions import ACTION_GROUPS, GROUP_LABELS, expand_groups
from notesmcp.security.scope import KINDS, current_actor, require_person
from notesmcp.services._shared import project_path
from notesmcp.services.pagination import Page, clip_limit, paged_window, query_fingerprint

# Settings lists a revoked key this long, then leaves it out unless asked.
REVOKED_KEYS_SHOWN_DAYS = 30


async def list_keys(agg: AggregatorService, *, include_revoked: bool = False) -> list[ak.APIKey]:
    """API keys newest first; keys revoked over ``REVOKED_KEYS_SHOWN_DAYS`` ago only with
    ``include_revoked``, so keys revoked long ago stop piling up on the page."""
    if include_revoked:
        return await ak.list_keys(agg.cache)
    since = agg.clock() - timedelta(days=REVOKED_KEYS_SHOWN_DAYS)
    return await ak.list_keys(agg.cache, revoked_since=since.astimezone(UTC).isoformat())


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
    """Create a key; the returned object carries the one-time token.

    Only a person may mint a person key, whatever route asks: an agent's changes wait for
    review, and a person key it made itself would skip that.
    """
    if kind == "person":
        require_person("mint a person key")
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


# What to do when a tool already has a key: keep the one in use (the default), replace the
# one named (it works until the new key is first used), or add another; a
# never-used key is always replaced.
ExistingKey = Literal["keep", "replace", "another"]


@dataclass(frozen=True, slots=True)
class LabelledKey:
    """The new key (with its one-time token), or the key in use that was kept instead."""

    minted: ak.MintedKey | None
    kept: ak.APIKey | None
    # The new key kept a limit of the key it replaces.
    kept_limits: bool = False


async def key_for_label(
    agg: AggregatorService,
    *,
    label: str,
    existing: ExistingKey,
    make: Callable[[], Awaitable[ak.MintedKey]],
    kind: str = "agent",
    replaces: str | None = None,
) -> LabelledKey:
    """One key per tool: pressing its button again does not pile up keys. ``kind`` is what
    ``make`` mints."""
    if existing == "replace":
        if replaces is None:
            raise ValidationError(field="replaces", reason="name the key to replace")
        return await _replace_key(agg, label, replaces, make, kind)
    if existing == "keep":
        in_use = [k for k in await live_keys(agg, label) if k.last_used_at]
        if in_use:
            return LabelledKey(minted=None, kept=in_use[0])
    made, kept_limits = await _fresh_key(agg, label, make, kind)
    return LabelledKey(minted=made, kept=None, kept_limits=kept_limits)


async def new_key_for_label(
    agg: AggregatorService,
    *,
    label: str,
    make: Callable[[], Awaitable[ak.MintedKey]],
) -> ak.MintedKey:
    """Make a person's key for ``label``, then revoke its never-used keys."""
    made, _ = await _fresh_key(agg, label, make, "person")
    return made


async def _fresh_key(
    agg: AggregatorService,
    label: str,
    make: Callable[[], Awaitable[ak.MintedKey]],
    kind: str,
) -> tuple[ak.MintedKey, bool]:
    """A key made for ``label``, whose never-used keys are then revoked, and whether it kept a
    limit of theirs.

    The new key comes first, so a failure leaves the old keys working. An agent key keeps each
    limit of the newest one it stands in for that was not chosen again.
    """
    unused = [k for k in await live_keys(agg, label) if k.last_used_at is None]
    kept_limits = False
    async with agg.cache.transaction():
        made = await make()
        if unused and kind == "agent":
            kept_limits = await agg.cache.add_missing_api_key_limits(made.prefix, unused[0].prefix)
    for key in unused:
        await _revoke_unused(agg, key)
    return made, kept_limits


async def _revoke_unused(agg: AggregatorService, key: ak.APIKey) -> None:
    """Revoke ``key`` unless it was used since it was listed (a client connecting just now)."""
    if key.kind == "person":
        require_person("revoke a person's key")
    await ak.revoke_if_unused(agg.cache, prefix=key.prefix)


async def _replace_key(
    agg: AggregatorService,
    label: str,
    replaces: str,
    make: Callable[[], Awaitable[ak.MintedKey]],
    kind: str,
) -> LabelledKey:
    """A new key for ``label`` that takes over key ``replaces`` (the one the person confirmed)
    when it is first used; until then the old key keeps its client working. It keeps each limit
    of the old key that was not chosen again: only Edit limits lets a tool reach more."""
    old = next((k for k in await live_keys(agg, label) if k.prefix == replaces), None)
    if old is None:
        raise ConflictError(
            "that key is no longer in use here; reload to see the current key",
            details={"replaces": replaces},
        )
    if old.kind == "person":
        require_person("replace a person's key")
    if old.scope == "read" or old.expires_at:
        raise ConflictError(
            "that key was made by hand to only read or to end on a date, which this button cannot "
            "keep; make the new one with New key",
            details={"replaces": replaces},
        )
    if kind == "person" and await agg.cache.has_api_key_limits(replaces):
        raise ValidationError(
            field="kind",
            reason="the key in use is limited, and a key that acts as you cannot be; "
            "revoke it first or replace it with an AI tool's key",
        )
    earlier = await agg.cache.list_api_key_handovers_to(replaces)
    async with agg.cache.transaction():
        made = await make()
        kept_limits = await agg.cache.add_missing_api_key_limits(made.prefix, replaces)
        await agg.cache.add_api_key_handover(made.prefix, replaces)
    for prefix in earlier:  # an earlier Replace whose new key was never used
        await ak.revoke_if_unused(agg.cache, prefix=prefix)
    return LabelledKey(minted=made, kept=None, kept_limits=kept_limits)


async def live_keys(agg: AggregatorService, label: str) -> list[ak.APIKey]:
    """The keys with this label that still work, newest first; a connected app's is not a tool's."""
    keys = await ak.list_keys(agg.cache)
    found = [k for k in keys if k.label == label and not k.revoked_at and not k.is_expired]
    apps = await agg.cache.oauth.list_connection_prefixes() if found else set()
    return [k for k in found if k.prefix not in apps]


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


async def describe_reach(agg: AggregatorService, prefix: str) -> str:
    """What key ``prefix`` reaches, in one line; empty for a key with no limits."""
    keys = [k for k in await ak.list_keys(agg.cache) if k.prefix == prefix]
    return "".join(v["reach"] for v in (await describe_limits(agg, keys)).values())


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


def fence_notice(keys: Sequence[ak.APIKey], *, require_auth: bool) -> str | None:
    """A warning while a fenced key is live but a local caller may still skip keys altogether."""
    live = any(k.is_fenced and not k.revoked_at and not k.is_expired for k in keys)
    return FENCE_NOTICE if live and not require_auth else None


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


async def revoke_own(agg: AggregatorService) -> None:
    """End the key the current call was made with, of any kind: a phone or tool signing out."""
    actor = current_actor()
    if actor is None or not await ak.revoke(agg.cache, prefix=actor.prefix):
        raise ValidationError(
            field="key", reason="this call was not made with a key, so none is ended"
        )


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


def expiry_after(days: int | None, *, now: datetime) -> datetime | None:
    """When a key minted now with a lifetime of ``days`` expires (None: never)."""
    if days is None:
        return None
    if days < 1:
        raise ValidationError(field="expires_days", reason="must be at least 1")
    return now + timedelta(days=days)


@dataclass(frozen=True, slots=True)
class KeysPage:
    """One page of keys, and the fence warning, which is about every key."""

    page: Page[ak.APIKey]
    fence_notice: str | None


async def page_keys(
    agg: AggregatorService, *, include_revoked: bool, limit: int, cursor: str | None
) -> KeysPage:
    """Keys minted on this server a page at a time (see :func:`list_keys`), without the ones
    behind connected apps, which have a list of their own."""
    size = clip_limit(limit)
    keys = await list_keys(agg, include_revoked=include_revoked)
    apps = await agg.cache.oauth.list_connection_prefixes()
    query = query_fingerprint("api_keys", include_revoked)
    page = paged_window([k for k in keys if k.prefix not in apps], cursor, size, query)
    return KeysPage(page, fence_notice(keys, require_auth=agg.settings.require_auth))
