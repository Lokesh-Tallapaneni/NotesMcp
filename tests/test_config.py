import os
from pathlib import Path

import pytest

from notesmcp.config import Settings, reveal
from notesmcp.core.errors import ConfigError
from notesmcp.registry import lookup


def _clear_notesmcp_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)


def test_defaults_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env in CWD
    monkeypatch.setenv("HOME", str(tmp_path))
    _clear_notesmcp_env(monkeypatch)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.log_level == "INFO"
    assert s.log_format == "text"
    assert s.web_host == "127.0.0.1"
    assert s.web_port == 8765


def test_env_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("NOTESMCP_WEB_PORT", "9999")
    s = Settings()
    assert s.log_level == "DEBUG"
    assert s.web_port == 9999


def test_invalid_log_level_raises(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_LOG_LEVEL", "NOPE")
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()


def test_resolves_display_timezone_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    s = Settings()
    assert s.display_timezone  # something gets resolved; never empty


def test_display_timezone_follows_the_server_timezone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Pacific/Kiritimati")
    assert Settings().display_timezone == "Pacific/Kiritimati"


def test_an_explicit_display_timezone_wins(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Pacific/Kiritimati")
    monkeypatch.setenv("NOTESMCP_DISPLAY_TIMEZONE", "Asia/Kolkata")
    assert Settings().display_timezone == "Asia/Kolkata"


def test_an_unknown_display_timezone_stops_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_DISPLAY_TIMEZONE", "Mars/Base")
    with pytest.raises(ConfigError, match="NOTESMCP_DISPLAY_TIMEZONE='Mars/Base'"):
        Settings()


def test_display_timezone_without_any_zone_is_the_host_zone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    import notesmcp.config as config

    # Without any zone set, the server's day and the shown dates both follow this computer.
    monkeypatch.setattr(config, "detect_local_zone", lambda: "Asia/Tokyo")
    s = Settings()
    assert s.display_timezone == s.timezone == "Asia/Tokyo"


async def test_postgres_requires_url(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.delenv("NOTESMCP_POSTGRES_URL", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()


async def test_postgres_pool_min_le_max(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "postgres")
    monkeypatch.setenv("NOTESMCP_POSTGRES_URL", "postgresql://a:b@h/d")
    monkeypatch.setenv("NOTESMCP_POSTGRES_POOL_MIN", "5")
    monkeypatch.setenv("NOTESMCP_POSTGRES_POOL_MAX", "2")
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings()


# --- GitHub backend validation ---


def test_github_backend_requires_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "octocat")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNERS", "octocat")
    monkeypatch.delenv("NOTESMCP_GITHUB_TOKEN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_GITHUB_TOKEN"):
        Settings()


def test_github_backend_requires_login(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNERS", "octocat")
    monkeypatch.delenv("NOTESMCP_GITHUB_LOGIN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_GITHUB_LOGIN"):
        Settings()


def test_github_backend_requires_owners(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "octocat")
    monkeypatch.delenv("NOTESMCP_GITHUB_OWNERS", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_GITHUB_OWNERS"):
        Settings()


def test_github_backend_loads_when_all_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "github")
    monkeypatch.setenv("NOTESMCP_GITHUB_TOKEN", "ghp_x")
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "octocat")
    monkeypatch.setenv("NOTESMCP_GITHUB_OWNERS", "octocat,anthropics")
    s = Settings()
    assert s.storage_backend == "github"
    assert reveal(s.github_token) == "ghp_x"
    assert s.github_login == "octocat"
    assert s.github_owners == "octocat,anthropics"
    assert s.github_request_timeout == 30.0


def test_github_settings_unaffected_for_sqlite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("NOTESMCP_GITHUB_TOKEN", raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.github_token is None


# --- Todoist backend validation ---


def test_todoist_backend_requires_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "todoist")
    monkeypatch.setenv("NOTESMCP_TODOIST_USER_ID", "42")
    monkeypatch.delenv("NOTESMCP_TODOIST_TOKEN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_TODOIST_TOKEN"):
        Settings()


def test_todoist_backend_loads_when_token_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "todoist")
    monkeypatch.setenv("NOTESMCP_TODOIST_TOKEN", "td_test")
    monkeypatch.setenv("NOTESMCP_TODOIST_USER_ID", "42")
    s = Settings()
    assert s.storage_backend == "todoist"
    assert reveal(s.todoist_token) == "td_test"
    assert s.todoist_request_timeout == 30.0


def test_todoist_token_optional_for_other_backends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("NOTESMCP_TODOIST_TOKEN", raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.todoist_token is None


# --- Azure DevOps backend validation ---


def test_azure_backend_requires_org(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "azure")
    monkeypatch.setenv("NOTESMCP_AZURE_PROJECT", "p")
    monkeypatch.setenv("NOTESMCP_AZURE_TOKEN", "pat_x")
    monkeypatch.setenv("NOTESMCP_AZURE_UPN", "u@org")
    monkeypatch.delenv("NOTESMCP_AZURE_ORG", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_AZURE_ORG"):
        Settings()


def test_azure_backend_requires_project(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "azure")
    monkeypatch.setenv("NOTESMCP_AZURE_ORG", "o")
    monkeypatch.setenv("NOTESMCP_AZURE_TOKEN", "pat_x")
    monkeypatch.setenv("NOTESMCP_AZURE_UPN", "u@org")
    monkeypatch.delenv("NOTESMCP_AZURE_PROJECT", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_AZURE_PROJECT"):
        Settings()


def test_azure_backend_requires_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "azure")
    monkeypatch.setenv("NOTESMCP_AZURE_ORG", "o")
    monkeypatch.setenv("NOTESMCP_AZURE_PROJECT", "p")
    monkeypatch.setenv("NOTESMCP_AZURE_UPN", "u@org")
    monkeypatch.delenv("NOTESMCP_AZURE_TOKEN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_AZURE_TOKEN"):
        Settings()


def test_azure_backend_loads_when_all_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "azure")
    monkeypatch.setenv("NOTESMCP_AZURE_ORG", "o")
    monkeypatch.setenv("NOTESMCP_AZURE_PROJECT", "p")
    monkeypatch.setenv("NOTESMCP_AZURE_TOKEN", "pat_x")
    monkeypatch.setenv("NOTESMCP_AZURE_UPN", "u@org")
    s = Settings()
    assert s.storage_backend == "azure"
    assert s.azure_org == "o"
    assert s.azure_project == "p"
    assert reveal(s.azure_token) == "pat_x"
    assert s.azure_upn == "u@org"
    assert s.azure_request_timeout == 30.0


def test_azure_vars_optional_for_other_backends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("NOTESMCP_AZURE_ORG", raising=False)
    monkeypatch.delenv("NOTESMCP_AZURE_PROJECT", raising=False)
    monkeypatch.delenv("NOTESMCP_AZURE_TOKEN", raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.azure_token is None


# --- Notion backend validation ---


def test_notion_backend_requires_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "notion")
    monkeypatch.setenv("NOTESMCP_NOTION_DATABASE_ID", "db_x")
    monkeypatch.setenv("NOTESMCP_NOTION_USER_ID", "user-x")
    monkeypatch.delenv("NOTESMCP_NOTION_TOKEN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_NOTION_TOKEN"):
        Settings()


def test_notion_backend_requires_database_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "notion")
    monkeypatch.setenv("NOTESMCP_NOTION_TOKEN", "secret_x")
    monkeypatch.setenv("NOTESMCP_NOTION_USER_ID", "user-x")
    monkeypatch.delenv("NOTESMCP_NOTION_DATABASE_ID", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_NOTION_DATABASE_ID"):
        Settings()


def test_notion_backend_loads_when_all_present(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "notion")
    monkeypatch.setenv("NOTESMCP_NOTION_TOKEN", "secret_x")
    monkeypatch.setenv("NOTESMCP_NOTION_DATABASE_ID", "db_x")
    monkeypatch.setenv("NOTESMCP_NOTION_USER_ID", "user-x")
    s = Settings()
    assert s.storage_backend == "notion"
    assert reveal(s.notion_token) == "secret_x"
    assert s.notion_database_id == "db_x"
    assert s.notion_user_id == "user-x"
    assert s.notion_request_timeout == 30.0


def test_notion_vars_optional_for_other_backends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("NOTESMCP_NOTION_TOKEN", raising=False)
    monkeypatch.delenv("NOTESMCP_NOTION_DATABASE_ID", raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.notion_token is None


# --- Dropbox backend validation ---


def test_dropbox_backend_requires_the_refresh_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "dropbox")
    monkeypatch.setenv("NOTESMCP_DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("NOTESMCP_DROPBOX_APP_SECRET", "s")
    monkeypatch.delenv("NOTESMCP_DROPBOX_REFRESH_TOKEN", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_DROPBOX_REFRESH_TOKEN"):
        Settings()


def test_dropbox_backend_loads_with_key_secret_and_refresh_token(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "dropbox")
    monkeypatch.setenv("NOTESMCP_DROPBOX_APP_KEY", "k")
    monkeypatch.setenv("NOTESMCP_DROPBOX_APP_SECRET", "s")
    monkeypatch.setenv("NOTESMCP_DROPBOX_REFRESH_TOKEN", "r")
    s = Settings()
    assert (s.dropbox_app_key, reveal(s.dropbox_app_secret), reveal(s.dropbox_refresh_token)) == (
        "k",
        "s",
        "r",
    )


# --- S3 backend validation ---


def test_s3_backend_requires_all_creds(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """One missing credential raises and names it."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("NOTESMCP_S3_BUCKET", "my-bucket")
    monkeypatch.setenv("NOTESMCP_S3_REGION", "us-east-1")
    monkeypatch.setenv("NOTESMCP_S3_ACCESS_KEY_ID", "AKIAXXXX")
    monkeypatch.delenv("NOTESMCP_S3_SECRET_ACCESS_KEY", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_S3_SECRET_ACCESS_KEY"):
        Settings()


def test_s3_backend_loads_when_all_present(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("NOTESMCP_S3_BUCKET", "my-bucket")
    monkeypatch.setenv("NOTESMCP_S3_REGION", "us-east-1")
    monkeypatch.setenv("NOTESMCP_S3_ACCESS_KEY_ID", "AKIAXXXX")
    monkeypatch.setenv("NOTESMCP_S3_SECRET_ACCESS_KEY", "secret")
    s = Settings()
    assert s.storage_backend == "s3"
    assert s.s3_bucket == "my-bucket"
    assert s.s3_region == "us-east-1"
    assert s.s3_access_key_id == "AKIAXXXX"
    assert s.s3_secret_access_key is not None
    assert s.s3_secret_access_key.get_secret_value() == "secret"


# --- Google Drive backend validation ---


def test_gdrive_backend_requires_token_and_file_id(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "gdrive")
    monkeypatch.setenv("NOTESMCP_GDRIVE_CLIENT_ID", "c")
    monkeypatch.setenv("NOTESMCP_GDRIVE_CLIENT_SECRET", "s")
    monkeypatch.setenv("NOTESMCP_GDRIVE_REFRESH_TOKEN", "r")
    monkeypatch.delenv("NOTESMCP_GDRIVE_FILE_ID", raising=False)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="NOTESMCP_GDRIVE_FILE_ID"):
        Settings()


# --- Blob vars optional for other backends ---


def test_blob_vars_optional_for_other_backends(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", "sqlite")
    monkeypatch.delenv("NOTESMCP_DROPBOX_REFRESH_TOKEN", raising=False)
    monkeypatch.delenv("NOTESMCP_S3_BUCKET", raising=False)
    monkeypatch.delenv("NOTESMCP_GDRIVE_REFRESH_TOKEN", raising=False)
    s = Settings()
    assert s.storage_backend == "sqlite"
    assert s.dropbox_refresh_token is None
    assert s.s3_bucket is None
    assert s.gdrive_refresh_token is None


# --- Dashboard tunables ---


def test_dashboard_settings_defaults(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env in CWD
    _clear_notesmcp_env(monkeypatch)
    s = Settings()
    assert s.dashboard_stale_secs == 600
    assert s.dashboard_stale_task_days == 14


def test_dashboard_settings_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_DASHBOARD_STALE_SECS", "120")
    monkeypatch.setenv("NOTESMCP_DASHBOARD_STALE_TASK_DAYS", "7")
    s = Settings()
    assert s.dashboard_stale_secs == 120
    assert s.dashboard_stale_task_days == 7


# --- Multi-source aggregator settings ---


def test_per_source_identity_fields(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_GITHUB_LOGIN", "Lokesh-Tallapaneni")
    monkeypatch.setenv("NOTESMCP_NOTION_USER_ID", "abc-123")
    monkeypatch.setenv("NOTESMCP_AZURE_UPN", "user@example.com")
    monkeypatch.setenv("NOTESMCP_TODOIST_USER_ID", "42")
    s = Settings()
    assert s.github_login == "Lokesh-Tallapaneni"
    assert s.notion_user_id == "abc-123"
    assert s.azure_upn == "user@example.com"
    assert s.todoist_user_id == "42"


@pytest.mark.parametrize("name", ["github", "notion", "azure", "todoist", "local", "dropbox"])
def test_sync_settings_default_to_the_provider_policy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    s = Settings()
    policy = lookup.get(name).sync
    assert (s.stale_secs(name), s.ratelimit_floor(name)) == (
        policy.stale_secs,
        policy.ratelimit_floor,
    )


def test_the_flat_sync_settings_hold_no_defaults_of_their_own() -> None:
    fields = {
        name: info.default
        for name, info in Settings.model_fields.items()
        if name.endswith(("_stale_secs", "_ratelimit_floor")) and name != "dashboard_stale_secs"
    }
    assert fields
    assert set(fields.values()) == {None}


def test_a_family_setting_reaches_every_member(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_BLOB_STALE_SECS", "99")
    s = Settings()
    assert {s.stale_secs(n) for n in ("dropbox", "s3", "gdrive")} == {99}


def test_a_set_override_wins_over_the_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_GITHUB_STALE_SECS", "0")
    monkeypatch.setenv("NOTESMCP_GITHUB_RATELIMIT_FLOOR", "7")
    s = Settings()
    assert (s.stale_secs("github"), s.ratelimit_floor("github")) == (0, 7)


def test_background_sync_interval_default(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    s = Settings()
    assert s.background_sync_interval_secs == 30


def test_background_sync_interval_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NOTESMCP_BACKGROUND_SYNC_INTERVAL_SECS", "5")
    s = Settings()
    assert s.background_sync_interval_secs == 5


# --- Server time zone ---


def test_timezone_defaults_to_utc(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    assert Settings().timezone == "UTC"


def test_timezone_reads_an_iana_name_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_TIMEZONE", "Asia/Kolkata")
    assert Settings().timezone == "Asia/Kolkata"


def test_timezone_reads_the_env_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    (tmp_path / ".env").write_text("NOTESMCP_TIMEZONE=America/New_York\n", encoding="utf-8")
    assert Settings().timezone == "America/New_York"


@pytest.mark.parametrize("name", ["Asia/Calcutta_Typo", "IST", "", "UTC+5:30"])
def test_unknown_timezone_fails_startup_with_a_config_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    from notesmcp.core.errors import ConfigError

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_TIMEZONE", name)
    with pytest.raises(ConfigError, match="NOTESMCP_TIMEZONE"):
        Settings()


def test_idempotency_ttl_defaults_to_30_days(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    assert Settings().idempotency_ttl_days == 30


@pytest.mark.parametrize("value", ["1", "365"])
def test_idempotency_ttl_accepts_the_bounds(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_IDEMPOTENCY_TTL_DAYS", value)
    assert Settings().idempotency_ttl_days == int(value)


@pytest.mark.parametrize("value", ["0", "366", "-1", "a week"])
def test_idempotency_ttl_out_of_range_fails_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, value: str
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NOTESMCP_IDEMPOTENCY_TTL_DAYS", value)
    from pydantic import ValidationError

    with pytest.raises(ValidationError, match="idempotency_ttl_days"):
        Settings()


# --- config.toml ---


def _config_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, toml: str | None) -> Path:
    directory = tmp_path / "cfg"
    directory.mkdir()
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(directory))
    if toml is not None:
        (directory / "config.toml").write_text(toml, encoding="utf-8")
    return directory / "config.toml"


@pytest.mark.usefixtures("config_toml")
def test_config_toml_sets_a_value(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, 'web_port = 9001\nlog_level = "DEBUG"\n')
    s = Settings()
    assert (s.web_port, s.log_level) == (9001, "DEBUG")
    assert "web_port" in s.model_fields_set


@pytest.mark.usefixtures("config_toml")
def test_env_file_beats_config_toml(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, 'web_port = 9001\nweb_host = "0.0.0.0"\n')
    (tmp_path / ".env").write_text("NOTESMCP_WEB_PORT=9002\n", encoding="utf-8")
    s = Settings()
    assert (s.web_port, s.web_host) == (9002, "0.0.0.0")


@pytest.mark.usefixtures("config_toml")
def test_environment_beats_env_file_and_config_toml(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, "web_port = 9001\n")
    (tmp_path / ".env").write_text("NOTESMCP_WEB_PORT=9002\n", encoding="utf-8")
    monkeypatch.setenv("NOTESMCP_WEB_PORT", "9003")
    assert Settings().web_port == 9003


@pytest.mark.usefixtures("config_toml")
def test_a_missing_config_toml_is_fine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, None)
    assert Settings().web_port == 8765


@pytest.mark.usefixtures("config_toml")
@pytest.mark.parametrize(
    ("toml", "named"),
    [
        ("web_port = \n", "config.toml"),
        ("web_prot = 9001\n", "web_prot"),
        ('web_port = "nine"\n', "web_port"),
        ("github_token = 12345\n", "github_token"),
    ],
)
def test_a_bad_config_toml_fails_loudly_naming_the_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, toml: str, named: str
) -> None:
    from notesmcp.core.errors import ConfigError

    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    path = _config_dir(monkeypatch, tmp_path, toml)
    with pytest.raises(ConfigError) as caught:
        Settings()
    message = str(caught.value)
    assert str(path) in message
    assert named in message
    assert "12345" not in message


@pytest.mark.usefixtures("config_toml")
def test_startup_log_names_the_config_files_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    toml = _config_dir(monkeypatch, tmp_path, "web_port = 9001\n")
    (tmp_path / ".env").write_text("NOTESMCP_API_KEY=nmcp_secret_value\n", encoding="utf-8")
    with caplog.at_level("INFO", logger="notesmcp.config"):
        Settings().log_config_files()
    assert str(toml) in caplog.text
    assert str((tmp_path / ".env").resolve()) in caplog.text
    assert "nmcp_secret_value" not in caplog.text


@pytest.mark.usefixtures("config_toml")
def test_startup_log_says_when_no_config_file_is_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, None)
    with caplog.at_level("INFO", logger="notesmcp.config"):
        Settings().log_config_files()
    assert "config.toml: none" in caplog.text
    assert ".env: none" in caplog.text
