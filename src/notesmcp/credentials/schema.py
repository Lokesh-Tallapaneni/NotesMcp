from __future__ import annotations

import dataclasses
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Literal

from notesmcp.core.errors import CredentialValidationError

CredentialKind = Literal["secret", "text", "list"]
# Raises ValueError with a reason that never repeats the value (it may be a secret).
FieldValidator = Callable[[str], None]

_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_MAX_HOST_CHARS = 253
# Names that resolve only on a private network.
_PRIVATE_SUFFIXES = ("localhost", "local", "internal", "home.arpa", "lan", "intranet")


def check_public_host(host: str) -> None:
    """Raise ``ValueError`` unless ``host`` is a public DNS name.

    Refuses IP literals, ports, paths, user info, single-label and private-network names, so a
    credential that becomes part of a URL cannot point this server at a local service.
    """
    if not host or len(host) > _MAX_HOST_CHARS:
        raise ValueError("is not a host name")
    labels = host.split(".")
    if len(labels) < 2 or not all(_HOST_LABEL.fullmatch(label) for label in labels):
        raise ValueError("is not a public host name")
    if labels[-1].isdigit():
        raise ValueError("must be a host name, not an IP address")
    if any(host == s or host.endswith(f".{s}") for s in _PRIVATE_SUFFIXES):
        raise ValueError("names a private network host")


@dataclass(frozen=True, slots=True, kw_only=True)
class CredentialField:
    key: str
    env_var: str
    label: str
    kind: CredentialKind
    required: bool
    help_text: str | None = None
    # Checked on save and trial before any request; a blank value is left to ``required``.
    validate: FieldValidator | None = dataclasses.field(default=None, compare=False)


@dataclass(frozen=True, slots=True)
class CredentialSchema:
    source: str
    title: str
    fields: tuple[CredentialField, ...]

    def field(self, key: str) -> CredentialField:
        for f in self.fields:
            if f.key == key:
                return f
        raise KeyError(f"no field {key!r} in schema for source {self.source!r}")

    def required_fields(self) -> Iterator[CredentialField]:
        return (f for f in self.fields if f.required)

    def validate_required(self, creds: Mapping[str, str | None]) -> None:
        for f in self.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source=self.source,
                    field=f.key,
                )

    def validate_values(self, creds: Mapping[str, str | None]) -> None:
        """Run each field's validator on its non-blank value; the first failure names the field."""
        for f in self.fields:
            value = creds.get(f.key)
            if not value or f.validate is None:
                continue
            try:
                f.validate(value)
            except ValueError as e:
                raise CredentialValidationError(
                    f"{f.key} {e}", source=self.source, field=f.key
                ) from None


__all__ = [
    "CredentialField",
    "CredentialKind",
    "CredentialSchema",
    "FieldValidator",
    "check_public_host",
]
