"""Managed agents: create, change, delete, list their turns, resume paused threads.

Creating an agent mints its own agent key (without the inbox tools, since the supervisor owns its
inbox), registers its name for other agents, keeps the key encrypted with the master key and
starts it. Starting and stopping go through the supervisor, which runs only in ``--web``.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from notesmcp.agent_sessions import runtime_registry
from notesmcp.agent_sessions.managed import (
    DEFAULT_PAIR_LIMIT,
    TOKEN_KEY,
    token_source,
)
from notesmcp.agent_sessions.runtime import PERMISSION_MODES, ModelChoice
from notesmcp.agents import messaging
from notesmcp.cache import pair_chat_id
from notesmcp.config import Settings
from notesmcp.core.errors import (
    ConfigError,
    ConflictError,
    NotFoundError,
    SignedInOnlyError,
    ValidationError,
)
from notesmcp.core.ulid import new_ulid
from notesmcp.credentials.master_key import default_config_dir
from notesmcp.security import api_keys as ak
from notesmcp.services._agent_reads import STATE_TEXT, require_managed_agent, waiting_texts
from notesmcp.services.agent_chats import resume_chat
from notesmcp.services.automation_agent_runs import AGENT_DELETED, announce

if TYPE_CHECKING:
    from notesmcp.agent_sessions.supervisor import Supervisor
    from notesmcp.aggregator.service import AggregatorService
    from notesmcp.cache import StoredManagedAgent

logger = logging.getLogger(__name__)

# The supervisor answers the agent's messages, so its key never reads or acks its own inbox.
INBOX_ACTIONS: Final = frozenset({"receive_messages", "ack_messages"})
MIN_TIMEOUT_S: Final = 10
MAX_CAP_S: Final = 4 * 3600
# A role is one line the agent reads on every turn ("Writes and runs tests").
ROLE_MAX: Final = 120
_NOT_RUNNING: Final = "managed agents run only in the web server (notesmcp --web)"


@dataclass(frozen=True, slots=True)
class PausedThread:
    pair: str
    peer: str
    peer_name: str


@dataclass(frozen=True, slots=True)
class AgentView:
    id: str
    name: str
    runtime: str
    runtime_label: str
    workdir: str
    permission_mode: str
    model: str | None
    role: str | None
    idle_s: int | None
    cap_s: int | None
    key_prefix: str
    enabled: bool
    state: str
    state_text: str
    last_error: str | None
    paused: tuple[PausedThread, ...]
    # Shown only to a caller on this computer (it carries the session's token).
    attach_command: str | None
    created_at: str
    # When the turn it is answering began; None unless it is working.
    working_since: str | None
    # When it entered its state (a client counts a slow start from it).
    state_since: str | None = None
    # When a usage limit lets it answer again; None unless limited with a known reset.
    resume_at: str | None = None
    # The provider's models while it runs, when mode and model change without a restart.
    models: tuple[ModelChoice, ...] = ()
    switches_live: bool = False
    # False when read-only and edit limit only file edits (see ``RuntimeSpec``).
    asks_before_commands: bool = True
    # The permission modes it may have ("ask" needs a runtime that can ask).
    modes: tuple[str, ...] = PERMISSION_MODES


@dataclass(frozen=True, slots=True)
class RuntimeStatus:
    runtime: str
    label: str
    available: bool
    reason: str | None
    # The permission modes its agents may have.
    modes: tuple[str, ...] = PERMISSION_MODES
    # Whether it asks before running a command; one that never does is warned about in every mode.
    asks_before_commands: bool = True


def workdir_example() -> str:
    """A working-folder hint written the way the server's own system writes paths."""
    if sys.platform == "win32":
        return r"C:\work\project"
    if sys.platform == "darwin":
        return "/Users/you/project"  # personal-scan: allow
    return "/home/you/project"  # personal-scan: allow


def find_runtime_program(runtime: str) -> str | None:
    """Where the program behind ``runtime`` is on this computer, or None when it is missing."""
    spec = runtime_registry.get(runtime)
    found = spec.find_program() if spec is not None else None
    return found[0] if found else None


def runtimes_status() -> list[RuntimeStatus]:
    """Each runtime and whether its program is installed here (signing in is not checked)."""
    out = []
    for spec in runtime_registry.specs():
        found = find_runtime_program(spec.name) is not None
        reason = None if found else spec.missing_text()
        out.append(
            RuntimeStatus(
                spec.name, spec.label, found, reason, spec.modes, spec.asks_before_commands
            )
        )
    return out


async def _names(agg: AggregatorService, prefixes: set[str]) -> dict[str, str]:
    keyed = [p for p in prefixes if p != messaging.LOOPBACK_PREFIX]
    found = await agg.cache.agents.list_agent_names(keyed)
    names = {p: found.get(p, p) for p in keyed}
    if messaging.LOOPBACK_PREFIX in prefixes:
        names[messaging.LOOPBACK_PREFIX] = "You"
    return names


def _int_setting(settings: dict[str, Any], name: str) -> int | None:
    value = settings.get(name)
    return int(value) if isinstance(value, int | float) else None


async def _paused_pairs(agg: AggregatorService) -> dict[str, list[tuple[str, str]]]:
    """``(pair, peer)`` for each paused pair chat, by member prefix; the pair reads ``a|b``."""
    chats = [c for c in await agg.cache.agents.list_paused_chats() if c.kind == "pair"]
    members = await agg.cache.agents.list_members_of_chats([c.id for c in chats])
    paused: dict[str, list[tuple[str, str]]] = {}
    for chat in chats:
        sides = sorted(members[chat.id])
        for prefix in sides:
            peer = next((s for s in sides if s != prefix), prefix)
            paused.setdefault(prefix, []).append(("|".join(sides), peer))
    return paused


def _asks_before_commands(runtime: str) -> bool:
    spec = runtime_registry.get(runtime)
    return spec is None or spec.asks_before_commands


async def _views(
    agg: AggregatorService,
    rows: Sequence[StoredManagedAgent],
    sup: Supervisor | None,
    *,
    local: bool,
) -> list[AgentView]:
    """Every row's view from a fixed number of reads, however many agents there are."""
    paused = await _paused_pairs(agg)
    names = await _names(agg, {peer for r in rows for _, peer in paused.get(r.key_prefix, ())})
    idle = [r.key_prefix for r in rows if r.state == "idle"]
    waiting = await waiting_texts(agg.cache, idle, now=agg.clock())
    started = await _working_since(agg, rows)
    return [
        _view(
            r,
            sup,
            local=local,
            paused=paused.get(r.key_prefix, []),
            names=names,
            waiting=waiting,
            started=started,
        )
        for r in rows
    ]


def _view(
    row: StoredManagedAgent,
    sup: Supervisor | None,
    *,
    local: bool,
    paused: list[tuple[str, str]],
    names: dict[str, str],
    waiting: dict[str, str],
    started: dict[str, str],
) -> AgentView:
    model = row.settings.get("model")
    models = sup.models_of(row.id) if sup is not None else None
    return AgentView(
        id=row.id,
        name=row.name,
        runtime=row.runtime,
        runtime_label=runtime_registry.label(row.runtime),
        workdir=row.workdir,
        permission_mode=row.permission_mode,
        model=model if isinstance(model, str) else None,
        role=row.role,
        idle_s=_int_setting(row.settings, "idle_s"),
        cap_s=_int_setting(row.settings, "cap_s"),
        key_prefix=row.key_prefix,
        enabled=row.enabled,
        state=row.state,
        state_text=waiting.get(row.key_prefix) or STATE_TEXT.get(row.state, row.state),
        last_error=row.last_error,
        paused=tuple(PausedThread(pair, peer, names[peer]) for pair, peer in paused),
        attach_command=sup.attach_command(row.id) if sup is not None and local else None,
        created_at=row.created_at,
        working_since=started.get(row.id) if row.state == "working" else None,
        state_since=row.state_since,
        resume_at=row.resume_at if row.state == "limited" else None,
        models=models or (),
        switches_live=models is not None,
        asks_before_commands=_asks_before_commands(row.runtime),
        modes=_modes(row.runtime),
    )


async def _working_since(
    agg: AggregatorService, rows: Sequence[StoredManagedAgent]
) -> dict[str, str]:
    """When each working agent's earliest running turn began, by agent id."""
    if not any(r.state == "working" for r in rows):
        return {}
    started: dict[str, str] = {}
    for turn in await agg.cache.agents.list_working_agent_turns():
        started.setdefault(turn.agent_id, turn.started_at)
    return started


async def list_agents(
    agg: AggregatorService, sup: Supervisor | None, *, local: bool
) -> list[AgentView]:
    return await _views(agg, await agg.cache.agents.list_managed_agents(), sup, local=local)


async def recent_workdirs(agg: AggregatorService, *, limit: int = 5) -> list[str]:
    """The folders agents work in, the most recently changed agent's first, each once."""
    rows = sorted(
        await agg.cache.agents.list_managed_agents(), key=lambda r: r.updated_at, reverse=True
    )
    return list(dict.fromkeys(r.workdir for r in rows))[:limit]


async def get_agent(
    agg: AggregatorService, sup: Supervisor | None, agent_id: str, *, local: bool
) -> AgentView:
    row = await require_managed_agent(agg.cache, agent_id)
    return (await _views(agg, [row], sup, local=local))[0]


def _checked_role(role: str) -> str:
    role = role.strip()
    if "\n" in role or "\r" in role:
        raise ValidationError(field="role", reason="Keep the role to one line.")
    if len(role) > ROLE_MAX:
        raise ValidationError(field="role", reason=f"Keep the role to {ROLE_MAX} characters.")
    return role


def _checked_runtime(runtime: str) -> str:
    if runtime not in runtime_registry.names():
        allowed = ", ".join(runtime_registry.names())
        raise ValidationError(field="runtime", reason=f"Use one of: {allowed}.")
    return runtime


def _checked_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise ValidationError(field="name", reason="Give the agent a name.")
    if len(name) > messaging.DISPLAY_NAME_MAX or not name.isprintable():
        raise ValidationError(
            field="name",
            reason=f"Use at most {messaging.DISPLAY_NAME_MAX} printable characters.",
        )
    return name


def _protected_dirs(settings: Settings) -> list[Path]:
    """Directories an agent's workdir must not contain: the server's own secrets and data.

    The master key (``<config dir>/master.key``) decrypts every stored credential, and the data
    directory holds the database, attachments and each agent's state. An agent reads anything
    under its workdir, so a workdir that sits at or above one of these would expose them.
    """
    dirs = [default_config_dir(), settings.sqlite_path.parent]
    return [d.expanduser().resolve() for d in dirs]


def checked_workdir(workdir: str, settings: Settings) -> str:
    """The resolved working folder, refused when an agent may not work there."""
    path = Path(workdir.strip()).expanduser()
    if not workdir.strip() or not path.is_absolute():
        raise ValidationError(field="workdir", reason="Give the full path of a folder.")
    if not path.is_dir():
        raise ValidationError(
            field="workdir", reason=f"There is no folder {path} on this computer."
        )
    resolved = path.resolve()
    if resolved == resolved.parent or resolved == Path.home().resolve():
        raise ValidationError(
            field="workdir",
            reason="Pick a project folder, not a drive root or your home folder.",
        )
    for protected in _protected_dirs(settings):
        if protected == resolved or protected.is_relative_to(resolved):
            raise ValidationError(
                field="workdir",
                reason="That folder holds the server's own keys or data; pick another.",
            )
    return str(resolved)


def _checked_mode(mode: str, runtime: str) -> str:
    if mode not in PERMISSION_MODES:
        raise ValidationError(field="permission_mode", reason="Use read-only, edit, ask or full.")
    if mode not in _modes(runtime):
        label = runtime_registry.label(runtime)
        reason = f"{label} cannot ask you about a tool call; use read-only, edit or full."
        raise ValidationError(field="permission_mode", reason=reason)
    return mode


def _modes(runtime: str) -> tuple[str, ...]:
    """The permission modes an agent of ``runtime`` may have."""
    spec = runtime_registry.get(runtime)
    return spec.modes if spec is not None else PERMISSION_MODES


def _checked_seconds(value: int | None, field: str, default_max: int) -> int | None:
    if value is not None and not MIN_TIMEOUT_S <= value <= default_max:
        raise ValidationError(
            field=field, reason=f"Use a number of seconds from {MIN_TIMEOUT_S} to {default_max}."
        )
    return value


async def _require_free_name(
    agg: AggregatorService, name: str, *, other_than: str | None = None
) -> None:
    taken = await agg.cache.agents.get_managed_agent_by_name(name)
    if taken is not None and taken.id != other_than:
        raise ConflictError(f"An agent named {taken.name} already exists.")


async def create_agent(
    agg: AggregatorService,
    sup: Supervisor | None,
    *,
    name: str,
    runtime: str,
    workdir: str,
    permission_mode: str = "read-only",
    projects: Sequence[str] = (),
    model: str | None = None,
    role: str | None = None,
    known_actions: frozenset[str],
    local: bool,
    signed_in: bool = False,
    runs_unasked_ok: bool = False,
) -> AgentView:
    """Add an agent with its own key and start it (when this server runs agents); ``local``
    is whether the caller is this computer, the only one shown how to attach to its session.

    Only this computer, or a person signed in to the web pages from any device (``signed_in``),
    may add an agent that runs any command: one with full access, or one whose runtime runs
    commands without asking whatever its mode. From another device that person must say so
    (``runs_unasked_ok``, the form's tick), and an API key from there may not at all.
    """
    name = _checked_name(name)
    runtime = _checked_runtime(runtime)
    mode = _checked_mode(permission_mode, runtime)
    trusted = local or signed_in
    if not trusted and mode == "full":
        raise SignedInOnlyError("give an agent full access")
    if not trusted and not _asks_before_commands(runtime):
        raise SignedInOnlyError("add an agent that runs commands without asking")
    unasked = mode == "full" or not _asks_before_commands(runtime)
    if unasked and not local and not runs_unasked_ok:
        raise ValidationError(
            field="runs_unasked_ok",
            reason="this agent runs commands on the server's computer without asking; "
            "send true to confirm you trust it to",
        )
    folder = checked_workdir(workdir, agg.settings)
    role = _checked_role(role) if role is not None else None
    await _require_free_name(agg, name)
    cache = agg.cache
    minted = await ak.mint(
        cache,
        label=f"Agent session: {name}",
        scope="write",
        kind="agent",
        projects=[(p, "write") for p in projects],
        actions=sorted(known_actions - INBOX_ACTIONS),
        known_actions=known_actions,
    )
    agent_id = new_ulid()
    settings: dict[str, Any] = {"model": model.strip()} if model and model.strip() else {}
    if role:
        settings["role"] = role
    try:
        await messaging.register(cache, prefix=minted.prefix, display_name=name)
        await agg.credential_store.set(token_source(agent_id), TOKEN_KEY, minted.token)
        await cache.agents.add_managed_agent(
            agent_id=agent_id,
            name=name,
            runtime=runtime,
            workdir=folder,
            permission_mode=mode,
            key_prefix=minted.prefix,
            settings=settings,
        )
    except BaseException:
        # Never leave a working key behind for an agent that does not exist.
        await ak.revoke(cache, prefix=minted.prefix)
        await agg.credential_store.delete(token_source(agent_id), TOKEN_KEY)
        raise
    logger.info("managed_agent_created", extra={"agent_id": agent_id, "runtime": runtime})
    try:
        if sup is not None:
            await sup.start_agent(agent_id)
        return await get_agent(agg, sup, agent_id, local=local)
    except BaseException:
        # The caller is told it was not added, so nothing may stay that starts later or runs on.
        try:
            await delete_agent(agg, sup, agent_id)
        except Exception:  # why it was not added is what the caller has to hear
            logger.exception("managed_agent_cleanup_failed", extra={"agent_id": agent_id})
            # The deletion undid its own revoking; the agent stays listed, but without access.
            await ak.revoke(cache, prefix=minted.prefix)
        raise


async def update_agent(
    agg: AggregatorService,
    sup: Supervisor | None,
    agent_id: str,
    *,
    name: str | None = None,
    workdir: str | None = None,
    permission_mode: str | None = None,
    model: str | None = None,
    role: str | None = None,
    idle_s: int | None = None,
    cap_s: int | None = None,
    runtime: str | None = None,
) -> AgentView:
    """Change an agent's settings; a running agent restarts (resuming its session) to use them.

    The role alone needs no restart: every turn reads it afresh. Nor do the mode and model of a
    runtime that switches live (``RuntimeCapability.SWITCH``): the mode applies to its next tool
    call, the model to its next turn. A new ``runtime`` starts a new
    session (another provider cannot resume this one) and drops the old provider's model; each
    chat's first turn after it carries a handoff memo of the chat's recent history.
    """
    row = await require_managed_agent(agg.cache, agent_id)
    fields: dict[str, Any] = {}
    if name is not None:
        fields["name"] = _checked_name(name)
        await _require_free_name(agg, fields["name"], other_than=agent_id)
    if workdir is not None:
        fields["workdir"] = checked_workdir(workdir, agg.settings)
    switch = runtime is not None and _checked_runtime(runtime) != row.runtime
    if switch:
        fields.update(runtime=runtime, session_ref=None)
    if permission_mode is not None or switch:
        mode = permission_mode if permission_mode is not None else row.permission_mode
        checked = _checked_mode(mode, fields.get("runtime", row.runtime))
        if checked != row.permission_mode:
            fields["permission_mode"] = checked
    role = _checked_role(role) if role is not None else None
    for key, value, top in (("idle_s", idle_s, 3600), ("cap_s", cap_s, MAX_CAP_S)):
        _checked_seconds(value, key, top)

    def changed(settings: dict[str, Any]) -> dict[str, Any]:
        """These changes made to ``settings``; the rest is kept as it is when applied."""
        settings = dict(settings)
        if switch:
            settings.pop("model", None)
            settings["handoff"] = {
                "from": runtime_registry.label(row.runtime),
                "at": agg.clock().isoformat(),
            }
        if model is not None:
            settings.pop("model", None)
            if model.strip():
                settings["model"] = model.strip()
        if role is not None:
            settings.pop("role", None)
            if role:
                settings["role"] = role
        for key, value in (("idle_s", idle_s), ("cap_s", cap_s)):
            if value is not None:
                settings[key] = value
        return settings

    if changed(row.settings) != row.settings:
        fields["settings"] = changed(row.settings)

    async def apply() -> None:
        # Read the settings again inside the write: a restart can wait a while, and a change
        # saved meanwhile (a role, say) must not be replaced by the snapshot taken before it.
        async with agg.cache.transaction():
            current = await require_managed_agent(agg.cache, agent_id)
            update = {k: v for k, v in fields.items() if k != "settings"}
            settings = changed(current.settings)
            if settings != current.settings:
                update["settings"] = settings
            if update:
                await agg.cache.agents.update_managed_agent(agent_id, **update)
            if "name" in fields:
                # In the same transaction: a name messaging refuses leaves the agent unrenamed.
                await messaging.register(
                    agg.cache, prefix=row.key_prefix, display_name=fields["name"]
                )
            if switch:
                # Another provider cannot resume these sessions; each conversation starts anew.
                await agg.cache.agents.delete_chat_sessions(agent_id)

    if "name" in fields:
        # Before anything stops: a refused name must not take a running agent down.
        await messaging.check_name(agg.cache, row.key_prefix, fields["name"])
    if not (_needs_restart(row, fields) and sup is not None and row.enabled):
        await apply()
    elif _switchable(row, fields):
        await apply()
        if not await sup.switch(agent_id):
            await sup.restart_agent(agent_id)
    else:
        await sup.restart_agent(agent_id, before_start=apply)
    return await get_agent(agg, sup, agent_id, local=True)


def _switchable(row: StoredManagedAgent, fields: dict[str, Any]) -> bool:
    """A change only of mode, model or role, which a runtime that switches live takes as is."""
    if set(fields) - {"settings", "permission_mode"}:
        return False
    settings = fields.get("settings", row.settings)
    keys = (set(settings) | set(row.settings)) - {"role", "model"}
    return all(settings.get(k) == row.settings.get(k) for k in keys)


def _needs_restart(row: StoredManagedAgent, fields: dict[str, Any]) -> bool:
    """A change the running process has to start again for: anything but the role."""
    if set(fields) - {"settings"}:
        return True
    roleless = {k: v for k, v in fields.get("settings", row.settings).items() if k != "role"}
    return roleless != {k: v for k, v in row.settings.items() if k != "role"}


async def delete_agent(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> None:
    """Stop it, revoke its key and forget it; messages sent to it stay unread, and the
    automations that ask it turn off, saying why."""
    row = await require_managed_agent(agg.cache, agent_id)
    if sup is not None:
        await sup.stop_agent(agent_id)
    # One block: a failure part way leaves the agent whole, so trying again works.
    async with agg.cache.transaction():
        await ak.revoke(agg.cache, prefix=row.key_prefix)
        for chat_id in await agg.cache.agents.remove_chat_member(row.key_prefix):
            await messaging.announce_chat(
                agg.cache, agg.publish_event, chat_id=chat_id, change="details"
            )
        await agg.credential_store.delete(token_source(agent_id), TOKEN_KEY)
        await agg.cache.agents.delete_managed_agent(agent_id)
        if await agg.cache.automation_agents.disable_automations_of_agent(
            agent_id, AGENT_DELETED.format(name=row.name), at=agg.clock().isoformat()
        ):
            await announce(agg, None, None, "skipped")
    if sup is not None:
        sup.forget_state_folder(agent_id)
    logger.info("managed_agent_deleted", extra={"agent_id": agent_id})


async def start_agent(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> AgentView:
    await require_managed_agent(agg.cache, agent_id)
    await _running(sup).start_agent(agent_id)
    return await get_agent(agg, sup, agent_id, local=False)


async def stop_agent(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> AgentView:
    await require_managed_agent(agg.cache, agent_id)
    await _running(sup).stop_agent(agent_id)
    return await get_agent(agg, sup, agent_id, local=False)


async def restart_agent(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> AgentView:
    await require_managed_agent(agg.cache, agent_id)
    await _running(sup).restart_agent(agent_id)
    return await get_agent(agg, sup, agent_id, local=False)


async def stop_answer(agg: AggregatorService, sup: Supervisor | None, agent_id: str) -> AgentView:
    """End the answer the agent is writing without trying it again."""
    await require_managed_agent(agg.cache, agent_id)
    await _running(sup).stop_answer(agent_id)
    return await get_agent(agg, sup, agent_id, local=False)


def _running(sup: Supervisor | None) -> Supervisor:
    if sup is None:
        raise ConfigError(_NOT_RUNNING)
    return sup


async def resume_pair(agg: AggregatorService, sup: Supervisor | None, pair: str) -> None:
    """Let the pair chat ``a|b`` paused by the reply limit run again."""
    sides = pair.split("|")
    chat = await agg.cache.agents.get_chat(pair_chat_id(*sides)) if len(sides) == 2 else None
    if chat is None or chat.paused_at is None:
        raise NotFoundError(f"no paused thread {pair}")
    await resume_chat(agg, sup, chat.id, publish_event=agg.publish_event)


__all__ = [
    "DEFAULT_PAIR_LIMIT",
    "INBOX_ACTIONS",
    "AgentView",
    "PausedThread",
    "RuntimeStatus",
    "create_agent",
    "delete_agent",
    "get_agent",
    "list_agents",
    "restart_agent",
    "resume_pair",
    "runtimes_status",
    "start_agent",
    "stop_agent",
    "stop_answer",
    "update_agent",
]
