from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from typing import Literal

from notesmcp.credentials.errors import CredentialValidationError

CredentialKind = Literal["secret", "text", "list"]


@dataclass(frozen=True, slots=True, kw_only=True)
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

    def validate_required(self, creds: Mapping[str, str | None]) -> None:
        for f in self.required_fields():
            if not creds.get(f.key):
                raise CredentialValidationError(
                    f"missing required credential: {f.key}",
                    source=self.source,
                    field=f.key,
                )


__all__ = ["CredentialField", "CredentialKind", "CredentialSchema"]
