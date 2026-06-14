from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

CredentialKind = Literal["secret", "text", "list"]


@dataclass(frozen=True, slots=True)
class CredentialField:
    key: str
    env_var: str
    label: str
    kind: CredentialKind
    required: bool
    help_text: str | None = None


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


__all__ = ["CredentialField", "CredentialKind", "CredentialSchema"]
