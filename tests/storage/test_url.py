"""NOTESMCP_DATABASE_URL: which backend, where, and a description that never shows a password."""

from __future__ import annotations

import importlib.util
import logging
from pathlib import Path

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.storage.contract import Backend
from notesmcp.storage.url import DatabaseUrl, describe, parse_database_url, redacted


@pytest.mark.parametrize(
    ("raw", "path"),
    [
        ("sqlite:///notes.db", Path("notes.db")),
        ("sqlite:///data/notes.db", Path("data/notes.db")),
        ("sqlite:////var/lib/notesmcp/notes.db", Path("/var/lib/notesmcp/notes.db")),
        ("sqlite:///C:/Users/USER/notes.db", Path("C:/Users/USER/notes.db")),
        ("sqlite:///:memory:", Path(":memory:")),
    ],
    ids=["relative", "relative-dir", "absolute", "windows-drive", "memory"],
)
def test_a_sqlite_url_names_a_file(raw: str, path: Path) -> None:
    url = parse_database_url(raw)
    assert url.backend is Backend.SQLITE
    assert url.path == path
    assert url.dsn is None


@pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
def test_a_postgres_url_keeps_its_dsn_and_names_host_and_database(scheme: str) -> None:
    url = parse_database_url(f"{scheme}://me:s3cret@db.example.com:5432/notes?sslmode=require")
    assert url.backend is Backend.POSTGRES
    assert url.dsn == "postgresql://me:s3cret@db.example.com:5432/notes?sslmode=require"
    assert (url.host, url.dbname, url.path) == ("db.example.com", "notes", None)


@pytest.mark.parametrize("raw", ["mysql://u@h/db", "notes.db", "", "sqlite://"])
def test_an_unknown_url_names_the_setting_and_the_schemes(raw: str) -> None:
    with pytest.raises(ConfigError) as caught:
        parse_database_url(raw)
    message = str(caught.value)
    assert "NOTESMCP_DATABASE_URL" in message
    assert all(s in message for s in ("sqlite:", "postgresql:", "postgres:"))


def test_a_postgres_url_without_a_database_name_is_refused() -> None:
    with pytest.raises(ConfigError, match="database name"):
        parse_database_url("postgresql://me:pw@host:5432/")


def test_postgres_without_the_driver_says_how_to_install_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name, *a: None if name == "psycopg" else real(name, *a)
    )
    with pytest.raises(ConfigError, match=r"install the postgres extra: uv sync --extra postgres"):
        parse_database_url("postgresql://me:pw@host/notes")


def test_describe_never_shows_the_password(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    url = parse_database_url("postgres://me:s3cret@db.example.com/notes")
    line = describe(url)
    assert line == "postgres (host db.example.com, db notes)"
    assert "s3cret" not in line and "s3cret" not in repr(url)
    assert "s3cret" not in caplog.text


def test_describe_names_the_sqlite_file() -> None:
    url = DatabaseUrl(backend=Backend.SQLITE, path=Path("C:/data/notes.db"))
    assert describe(url) == f"sqlite ({Path('C:/data/notes.db')})"


@pytest.mark.parametrize(
    ("raw", "shown"),
    [
        (
            "postgresql://app:s3cret@db.example.com:5432/notes?sslmode=require",
            "postgresql://app:<password>@db.example.com:5432/notes?sslmode=require",
        ),
        ("postgres://app@db.example.com/notes", "postgresql://app@db.example.com/notes"),
    ],
)
def test_redacted_keeps_everything_but_the_password(raw: str, shown: str) -> None:
    assert redacted(parse_database_url(raw)) == shown


def test_redacted_names_the_sqlite_file(tmp_path: Path) -> None:
    url = parse_database_url(f"sqlite:///{tmp_path / 'notes.db'}")
    assert redacted(url) == f"sqlite:///{tmp_path / 'notes.db'}"
