"""``NOTESMCP_DATABASE_URL``: which backend holds the data and where, never echoing a password."""

from __future__ import annotations

import importlib.util
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

from notesmcp.core.errors import ConfigError
from notesmcp.storage.contract import Backend

_SETTING = "NOTESMCP_DATABASE_URL"
_SCHEMES = "sqlite:///<file>, postgresql://<user>:<password>@<host>/<db> or postgres://..."


@dataclass(frozen=True, slots=True)
class DatabaseUrl:
    """A parsed database URL; ``dsn`` holds the Postgres password, so it is left out of ``repr``."""

    backend: Backend
    path: Path | None = None
    dsn: str | None = field(default=None, repr=False)
    host: str | None = None
    dbname: str | None = None


def parse_database_url(raw: str) -> DatabaseUrl:
    """A SQLite file or a Postgres server; anything else stops startup with what is allowed."""
    scheme, sep, rest = raw.strip().partition("://")
    scheme = scheme.lower()
    if sep and scheme == "sqlite" and rest.startswith("/") and len(rest) > 1:
        return DatabaseUrl(backend=Backend.SQLITE, path=Path(rest[1:]))
    if sep and scheme in ("postgresql", "postgres"):
        return _postgres(f"postgresql://{rest}")
    raise ConfigError(f"{_SETTING} must look like {_SCHEMES} (got a {scheme or 'blank'} URL)")


def _postgres(dsn: str) -> DatabaseUrl:
    parts = urlsplit(dsn)
    dbname = unquote(parts.path.lstrip("/"))
    if not parts.hostname or not dbname:
        raise ConfigError(f"{_SETTING} must name a host and a database name: {_SCHEMES}")
    _refuse_transaction_pooler(parts.hostname, parts.port)
    if importlib.util.find_spec("psycopg") is None:
        raise ConfigError(
            f"{_SETTING} names a Postgres database, but its driver is not installed: "
            "install the postgres extra: uv sync --extra postgres"
        )
    return DatabaseUrl(backend=Backend.POSTGRES, dsn=dsn, host=parts.hostname, dbname=dbname)


def _refuse_transaction_pooler(host: str, port: int | None) -> None:
    """A transaction-mode pooler hands each statement to any session: the write lock is lost."""
    if "-pooler" in host:
        raise ConfigError(
            f"{_SETTING} points at a transaction pooler ({host}); NotesMCP keeps one session "
            "open, so use the direct endpoint: the same host without -pooler"
        )
    if port == 6543:
        raise ConfigError(
            f"{_SETTING} points at a transaction pooler ({host}:6543); use the session pooler "
            "on port 5432 or the direct connection"
        )


def describe(url: DatabaseUrl) -> str:
    """One line for people: the backend and where it is, with no credentials."""
    if url.backend is Backend.SQLITE:
        return f"sqlite ({url.path})"
    return f"postgres (host {url.host}, db {url.dbname})"


def redacted(url: DatabaseUrl) -> str:
    """The URL to set, with ``<password>`` where the password was, so it can be printed."""
    if url.backend is Backend.SQLITE:
        return f"sqlite:///{url.path}"
    parts = urlsplit(url.dsn or "")
    if parts.password is None:
        return parts.geturl()
    user = f"{parts.username}:<password>@" if parts.username else ":<password>@"
    host = parts.netloc.rsplit("@", 1)[-1]
    return parts._replace(netloc=f"{user}{host}").geturl()


__all__ = ["DatabaseUrl", "describe", "parse_database_url", "redacted"]
