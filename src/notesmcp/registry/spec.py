"""Provider manifests: frozen data that describes a provider without importing its code."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar, Protocol

from notesmcp.core.errors import ConfigError
from notesmcp.credentials.schema import CredentialSchema

if TYPE_CHECKING:
    from pydantic import BaseModel

NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{1,23}$")
SHORT_CODE_PATTERN = re.compile(r"^[A-Z0-9]{2}$")
# Words that mean something in NOTESMCP_SOURCES or the cache, or that once named a store.
RESERVED_NAMES = frozenset({"blob", "sqlite", "postgres", "all", "none"})
MAX_TITLE_CHARS = 40


class Capability(StrEnum):
    """An optional ability a provider declares; each maps to the verbs it must then implement."""

    MARK_DONE = "mark_done"
    MARK_UNDONE = "mark_undone"
    SET_BODY = "set_body"
    SET_DUE = "set_due"
    SET_ASSIGNEE = "set_assignee"
    SET_STATUS = "set_remote_status"
    SET_REPEAT = "set_repeat"
    LABELS = "labels"
    COMMENT_WRITE = "add_comment"
    COMMENT_READ = "list_comments"
    REMOTE_SEARCH = "search_remote"
    WEBHOOK = "webhook"
    ATTACHMENTS = "attachments"
    FETCH_ATTACHMENT = "fetch_attachment"
    PEOPLE = "people"


# The verbs a provider must implement when it declares a capability (the capability Protocols
# in providers/contract.py; the write verbs among them are REMOTE_WRITES below).
CAPABILITY_VERBS: Mapping[Capability, tuple[str, ...]] = MappingProxyType(
    {
        Capability.MARK_DONE: ("mark_done",),
        Capability.MARK_UNDONE: ("mark_undone",),
        Capability.SET_BODY: ("set_body",),
        Capability.SET_DUE: ("set_due",),
        Capability.SET_ASSIGNEE: ("set_assignee",),
        Capability.SET_STATUS: ("set_remote_status",),
        Capability.SET_REPEAT: ("set_repeat", "format_repeat", "repeat_label"),
        Capability.LABELS: ("add_remote_label", "remove_remote_label"),
        Capability.COMMENT_WRITE: ("add_comment",),
        Capability.COMMENT_READ: ("list_comments",),
        Capability.REMOTE_SEARCH: ("search_remote", "import_remote"),
        Capability.WEBHOOK: ("handle_webhook",),
        Capability.ATTACHMENTS: ("extract_attachments",),
        Capability.FETCH_ATTACHMENT: ("fetch_attachment", "check_attachment_id"),
        Capability.PEOPLE: ("list_people",),
    }
)

# Each verb's capability, for callers that start from the verb.
VERB_CAPABILITY: Mapping[str, Capability] = MappingProxyType(
    {verb: capability for capability, verbs in CAPABILITY_VERBS.items() for verb in verbs}
)


@dataclass(frozen=True, slots=True)
class RemoteWrite:
    """A write the aggregator sends to a provider for one of its items."""

    # What a refusal names: "Azure DevOps cannot change the body."
    action: str
    # The one value the verb takes beside the item (``external_id``, ``external_url``), if any.
    argument: str | None = None


# Every remote write verb (the contract's ``RemoteWriter``); each is a verb of a capability above.
REMOTE_WRITES: Mapping[str, RemoteWrite] = MappingProxyType(
    {
        "mark_done": RemoteWrite("mark an item done"),
        "mark_undone": RemoteWrite("reopen a done item"),
        "set_body": RemoteWrite("change the body", "body"),
        "set_due": RemoteWrite("change the due date", "due_at"),
        "add_comment": RemoteWrite("add a comment", "body"),
        "set_assignee": RemoteWrite("change the assignee", "assignee"),
        "set_remote_status": RemoteWrite("change the status", "status"),
        "set_repeat": RemoteWrite("set a repeat rule", "phrase"),
        "add_remote_label": RemoteWrite("add a label", "label"),
        "remove_remote_label": RemoteWrite("remove a label", "label"),
    }
)

# Capabilities that change something in the provider: a file feed may declare none of them.
WRITE_CAPABILITIES: frozenset[Capability] = frozenset(
    c for c, verbs in CAPABILITY_VERBS.items() if set(verbs) & set(REMOTE_WRITES)
)


class SourceKind(StrEnum):
    """What a source is to the person: a service they sign in to, or a file NotesMCP reads."""

    SERVICE = "service"
    FILE_FEED = "file_feed"


# Pure hooks read without I/O, on the class, so they work while the source is unconfigured;
# every other verb is awaited.
SYNC_HOOKS: frozenset[str] = frozenset(
    {"format_repeat", "repeat_label", "extract_attachments", "check_attachment_id"}
)


class ProviderClass(Protocol):
    """What the registry checks on a loaded provider class."""

    CREDENTIAL_SCHEMA: ClassVar[CredentialSchema]
    is_remote: bool


@dataclass(frozen=True, slots=True, kw_only=True)
class Display:
    """How rows and cards show a provider."""

    short_code: str
    # Provider ids that are not references a person uses are not shown beside the title.
    hide_ref: bool = False

    def __post_init__(self) -> None:
        if not SHORT_CODE_PATTERN.match(self.short_code):
            raise ConfigError(f"short_code {self.short_code!r} must be two characters A-Z or 0-9")


@dataclass(frozen=True, slots=True, kw_only=True)
class SyncPolicy:
    """Background sync budget; every provider states both values."""

    stale_secs: int
    # Requests kept in reserve; 0 for a provider that reports no limit.
    ratelimit_floor: int

    def __post_init__(self) -> None:
        if self.stale_secs < 0 or self.ratelimit_floor < 0:
            raise ConfigError(
                f"SyncPolicy values must not be negative: stale_secs={self.stale_secs}, "
                f"ratelimit_floor={self.ratelimit_floor}"
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class WebhookSpec:
    """Inbound webhook delivery: the replay-cache header and the HMAC secret's credential key."""

    delivery_header: str
    secret_field: str = "webhook_secret"

    def __post_init__(self) -> None:
        if not self.delivery_header or self.delivery_header != self.delivery_header.lower():
            raise ConfigError(
                f"delivery_header {self.delivery_header!r} must be a non-empty lower-case header"
            )


# What most remote trackers can edit; a spec adds or removes from it.
REMOTE_EDITS = frozenset(
    {
        Capability.MARK_DONE,
        Capability.SET_DUE,
        Capability.SET_ASSIGNEE,
        Capability.SET_STATUS,
        Capability.LABELS,
        Capability.COMMENT_WRITE,
        Capability.COMMENT_READ,
        Capability.REMOTE_SEARCH,
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProviderSpec:
    """One provider's manifest; ``name`` is permanent (stored in items and credentials)."""

    name: str
    title: str
    display: Display
    credentials: CredentialSchema
    load_source: Callable[[], type[ProviderClass]] = field(compare=False)
    sync: SyncPolicy
    capabilities: frozenset[Capability] = frozenset()
    webhook: WebhookSpec | None = None
    # Providers that share one cache and stale setting (dropbox, s3, gdrive -> "blob").
    family: str | None = None
    # Display order (lower first, then by name); a provider without one sorts after the built-ins.
    order: int = 1000
    # Loads the provider's own settings model (``Settings.provider(name).own``), if it has one;
    # imported only when called, like ``load_source``, so reading a spec loads no pydantic.
    load_settings: Callable[[], type[BaseModel]] | None = field(default=None, compare=False)
    # A file feed is read-only: the file is the truth, and each sync rebuilds its copy.
    kind: SourceKind = SourceKind.SERVICE
    # How an item's own number reads where it comes from ("repo#42", "AB#1234"), from its external
    # id; None (or a None answer) shows this server's number (#123) instead.
    item_ref: Callable[[str], str | None] | None = field(default=None, compare=False)
    # The reverse, for search: the external ids (a LIKE pattern, ``ESCAPE '!'``) that a typed
    # reference names, or None when the reference is not this provider's.
    item_ref_pattern: Callable[[str], str | None] | None = field(default=None, compare=False)

    def __post_init__(self) -> None:
        _check_name(self.name)
        _check_title(self.name, self.title)
        _check_credentials(self)
        _check_capabilities(self)
        if self.family is not None and not NAME_PATTERN.match(self.family):
            raise ConfigError(f"provider {self.name!r}: family {self.family!r} is not a valid name")


def _check_name(name: str) -> None:
    if not NAME_PATTERN.match(name):
        raise ConfigError(f"provider name {name!r} must match {NAME_PATTERN.pattern}")
    if name in RESERVED_NAMES:
        raise ConfigError(f"provider name {name!r} is reserved")


def _check_title(name: str, title: str) -> None:
    if not title.strip() or len(title) > MAX_TITLE_CHARS:
        raise ConfigError(f"provider {name!r}: title must be 1-{MAX_TITLE_CHARS} characters")
    if any(ch in "<>" or not ch.isprintable() for ch in title):
        raise ConfigError(f"provider {name!r}: title must be plain text")


def _check_credentials(spec: ProviderSpec) -> None:
    schema = spec.credentials
    if schema.source != spec.name:
        raise ConfigError(
            f"provider {spec.name!r}: credentials name source {schema.source!r}, not the provider"
        )
    if schema.title != spec.title:
        raise ConfigError(f"provider {spec.name!r}: credentials title {schema.title!r} differs")
    prefix = f"NOTESMCP_{spec.name.upper()}_"
    for f in schema.fields:
        if f.kind == "secret" and not f.env_var.startswith(prefix):
            raise ConfigError(
                f"provider {spec.name!r}: secret {f.key!r} env var {f.env_var} must start with "
                f"{prefix}"
            )


def _check_capabilities(spec: ProviderSpec) -> None:
    unknown = [c for c in spec.capabilities if not isinstance(c, Capability)]
    if unknown:
        raise ConfigError(f"provider {spec.name!r}: unknown capabilities {unknown!r}")
    declares_webhook = Capability.WEBHOOK in spec.capabilities
    if declares_webhook != (spec.webhook is not None):
        raise ConfigError(
            f"provider {spec.name!r}: the webhook capability and a webhook spec go together"
        )
    writes = sorted(c.value for c in spec.capabilities & WRITE_CAPABILITIES)
    if spec.kind is SourceKind.FILE_FEED and writes:
        raise ConfigError(
            f"provider {spec.name!r}: a file feed is read-only and cannot declare "
            f"{', '.join(writes)}"
        )
    if spec.webhook is not None:
        keys = {f.key for f in spec.credentials.fields}
        if spec.webhook.secret_field not in keys:
            raise ConfigError(
                f"provider {spec.name!r}: webhook secret_field {spec.webhook.secret_field!r} "
                "is not a credential field"
            )


__all__ = [
    "CAPABILITY_VERBS",
    "MAX_TITLE_CHARS",
    "NAME_PATTERN",
    "REMOTE_EDITS",
    "REMOTE_WRITES",
    "RESERVED_NAMES",
    "SHORT_CODE_PATTERN",
    "SYNC_HOOKS",
    "VERB_CAPABILITY",
    "WRITE_CAPABILITIES",
    "Capability",
    "Display",
    "ProviderClass",
    "ProviderSpec",
    "RemoteWrite",
    "SourceKind",
    "SyncPolicy",
    "WebhookSpec",
]
