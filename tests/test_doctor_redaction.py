"""Doctor redacts secret fields."""

from __future__ import annotations

from notesmcp.doctor import _redact


def test_redact_hides_github_token() -> None:
    d = {"github_token": "ghp_secret123", "github_owner": "o"}
    redacted = _redact(d)
    assert redacted["github_token"] == "***"
    assert redacted["github_owner"] == "o"


def test_redact_hides_the_database_url() -> None:
    d = {"database_url": "postgresql://u:p@h/db", "sqlite_path": "/tmp/x.db"}
    redacted = _redact(d)
    assert redacted["database_url"] == "***"
    assert redacted["sqlite_path"] == "/tmp/x.db"


def test_redact_hides_todoist_token() -> None:
    d = {"todoist_token": "td_secret_xyz", "todoist_cache_path": "/tmp/x.db"}
    redacted = _redact(d)
    assert redacted["todoist_token"] == "***"
    assert redacted["todoist_cache_path"] == "/tmp/x.db"


def test_redact_hides_azure_token() -> None:
    d = {"azure_token": "pat_secret", "azure_org": "o"}
    redacted = _redact(d)
    assert redacted["azure_token"] == "***"
    assert redacted["azure_org"] == "o"


def test_redact_hides_notion_token() -> None:
    d = {"notion_token": "secret_notion_xyz", "notion_database_id": "db_abc"}
    redacted = _redact(d)
    assert redacted["notion_token"] == "***"
    assert redacted["notion_database_id"] == "db_abc"


def test_redact_hides_blob_secrets() -> None:
    d = {
        "dropbox_app_secret": "dropbox_secret",
        "dropbox_refresh_token": "secret_dropbox_refresh",
        "dropbox_path": "/notesmcp.json",
        "s3_secret_access_key": "aws_secret_xyz",
        "s3_access_key_id": "AKIAXXXX",
        "gdrive_client_secret": "secret_gdrive",
        "gdrive_refresh_token": "secret_gdrive_refresh",
        "gdrive_file_id": "1BxiMVs0XRA5",
    }
    redacted = _redact(d)
    assert redacted["dropbox_app_secret"] == "***"
    assert redacted["dropbox_refresh_token"] == "***"
    assert redacted["dropbox_path"] == "/notesmcp.json"
    assert redacted["s3_secret_access_key"] == "***"
    assert redacted["s3_access_key_id"] == "***"  # the schema marks it secret
    assert redacted["gdrive_client_secret"] == "***"
    assert redacted["gdrive_refresh_token"] == "***"
    assert redacted["gdrive_file_id"] == "1BxiMVs0XRA5"
