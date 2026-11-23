"""Structural conformance of remote adapters to the RemoteAdapter Protocol.

Pure structural checks — no `.open()` calls and no I/O. `runtime_checkable`
Protocols only inspect declared attributes, so constructing the adapter
shells is enough.
"""

from __future__ import annotations

from pathlib import Path

from notesmcp.adapters.azure.adapter import AzureDevOpsAdapter
from notesmcp.adapters.blob import BlobAdapter
from notesmcp.adapters.github.adapter import GitHubAdapter
from notesmcp.adapters.notion.adapter import NotionAdapter
from notesmcp.adapters.postgres.adapter import PostgresAdapter
from notesmcp.adapters.sqlite.adapter import SQLiteAdapter
from notesmcp.adapters.todoist.adapter import TodoistAdapter
from notesmcp.core.ports import RemoteAdapter, StorageAdapter


def test_github_is_remote(tmp_path: Path) -> None:
    ad = GitHubAdapter(token="t", owner="o", repo="r", cache_path=tmp_path / "gh.db")
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_azure_is_remote(tmp_path: Path) -> None:
    ad = AzureDevOpsAdapter(org="o", project="p", token="t", cache_path=tmp_path / "az.db")
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_notion_is_remote(tmp_path: Path) -> None:
    ad = NotionAdapter(token="t", database_id="db", cache_path=tmp_path / "n.db")
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_todoist_is_remote(tmp_path: Path) -> None:
    ad = TodoistAdapter(token="t", cache_path=tmp_path / "td.db")
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_dropbox_is_remote(tmp_path: Path) -> None:
    ad = BlobAdapter.for_store(
        "dropbox",
        cache_path=tmp_path / "dp.db",
        app_key="k",
        app_secret="s",
        refresh_token="r",
        path="/x.json",
    )
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_s3_is_remote(tmp_path: Path) -> None:
    ad = BlobAdapter.for_store(
        "s3",
        cache_path=tmp_path / "s3.db",
        bucket="b",
        key="k",
        region="us-east-1",
        access_key_id="a",
        secret_access_key="s",
    )
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_gdrive_is_remote(tmp_path: Path) -> None:
    ad = BlobAdapter.for_store(
        "gdrive",
        cache_path=tmp_path / "gd.db",
        client_id="c",
        client_secret="s",
        refresh_token="r",
        file_id="f",
    )
    assert isinstance(ad, StorageAdapter)
    assert isinstance(ad, RemoteAdapter)


def test_sqlite_is_not_remote(tmp_path: Path) -> None:
    ad = SQLiteAdapter(path=tmp_path / "notes.db")
    assert isinstance(ad, StorageAdapter)
    assert not isinstance(ad, RemoteAdapter)


def test_postgres_is_not_remote() -> None:
    ad = PostgresAdapter(url="postgresql://nobody@localhost/none")
    assert isinstance(ad, StorageAdapter)
    assert not isinstance(ad, RemoteAdapter)
