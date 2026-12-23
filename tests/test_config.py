import os
import re
from pathlib import Path

import pytest

import notesmcp
from notesmcp.config import Settings, unknown_env_vars
from notesmcp.core.errors import ConfigError
from notesmcp.registry import lookup
from tests.databases import SQLITE_DEFAULT


def _clear_notesmcp_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)


def test_defaults_load(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)  # no .env in CWD
    monkeypatch.setenv("HOME", str(tmp_path))
    _clear_notesmcp_env(monkeypatch)
    s = Settings()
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


# --- Retired settings ---


@pytest.mark.parametrize(
    ("variable", "value", "named"),
    [
        ("NOTESMCP_POSTGRES_URL", "postgresql://a:b@h/d", "NOTESMCP_DATABASE_URL"),
        ("NOTESMCP_POSTGRES_POOL_MAX", "4", "NOTESMCP_DATABASE_POOL_MAX"),
        ("NOTESMCP_POSTGRES_POOL_MIN", "1", "NOTESMCP_DATABASE_POOL_MAX"),
        ("NOTESMCP_STORAGE_BACKEND", "sqlite", "NOTESMCP_SOURCES=local"),
        (
            "NOTESMCP_STORAGE_BACKEND",
            "postgres",
            "NOTESMCP_SOURCES=local and NOTESMCP_DATABASE_URL",
        ),
        ("NOTESMCP_STORAGE_BACKEND", "dropbox", "NOTESMCP_SOURCES=local,dropbox"),
        ("NOTESMCP_STORAGE_BACKEND", "github", "NOTESMCP_SOURCES=local,github"),
    ],
)
def test_a_retired_setting_stops_startup_naming_its_replacement(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, variable: str, value: str, named: str
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv(variable, value)
    with pytest.raises(ConfigError, match=f"{variable} is no longer read.*{named}"):
        Settings()


def test_a_retired_setting_in_the_env_file_stops_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    (tmp_path / ".env").write_text("NOTESMCP_POSTGRES_URL=postgresql://a:b@h/d\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="NOTESMCP_POSTGRES_URL is no longer read"):
        Settings()


@pytest.mark.usefixtures("config_toml")
def test_a_retired_setting_in_config_toml_stops_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, 'storage_backend = "s3"\n')
    with pytest.raises(ConfigError, match=r"storage_backend is no longer read.*local,s3"):
        Settings()


def test_the_retired_password_is_never_in_the_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_POSTGRES_URL", "postgresql://a:hunter2@h/d")
    with pytest.raises(ConfigError) as caught:
        Settings()
    assert "hunter2" not in str(caught.value)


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
def test_a_setting_no_longer_read_in_config_toml_is_ignored_with_a_warning(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(
        monkeypatch, tmp_path, 'github_owner = "acme"\nazure_cache_path = "x.db"\nweb_port = 9001\n'
    )
    with caplog.at_level("WARNING", logger="notesmcp.config"):
        s = Settings()
    assert s.web_port == 9001
    ignored = sorted(r.setting for r in caplog.records if r.msg == "setting_ignored")  # type: ignore[attr-defined]
    assert ignored == ["azure_cache_path", "github_owner"]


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


@pytest.mark.usefixtures("config_toml")
def test_startup_names_a_notesmcp_variable_nothing_reads_but_never_its_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    _config_dir(monkeypatch, tmp_path, None)
    monkeypatch.setenv("NOTESMCP_GITHUB_STALE_SEC", "typo-value")
    monkeypatch.setenv("NOTESMCP_GITHUB_STALE_SECS", "60")
    (tmp_path / ".env").write_text("NOTESMCP_WEB_PROT=typo-value\nOTHER=x\n", encoding="utf-8")
    with caplog.at_level("INFO", logger="notesmcp.config"):
        Settings().log_config_files()
    warned = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    assert warned == [
        "Ignored, no setting has these names: NOTESMCP_GITHUB_STALE_SEC, NOTESMCP_WEB_PROT"
    ]
    assert "typo-value" not in caplog.text


@pytest.mark.parametrize(
    "name",
    ["NOTESMCP_GITHUB_TOKEN", "NOTESMCP_PLUGINS", "NOTESMCP_STORAGE_BACKEND", "NOTESMCP_LOG_LEVEL"],
)
def test_a_credential_a_direct_variable_a_retired_name_or_a_field_is_known(name: str) -> None:
    assert unknown_env_vars([name, "PATH"], Settings.model_fields) == []


def test_every_notesmcp_variable_the_code_names_is_known() -> None:
    # A new os.environ read must be added to OTHER_ENV_VARS, or startup would call it a typo.
    named = {
        match
        for path in Path(notesmcp.__file__).parent.rglob("*.py")
        for match in re.findall(r"[\"'](NOTESMCP_[A-Z0-9_]*[A-Z0-9])[\"']", path.read_text("utf-8"))
    }
    assert unknown_env_vars(named, Settings.model_fields) == []


@SQLITE_DEFAULT
def test_without_a_database_url_the_database_is_sqlite_at_sqlite_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "n.db"))
    db = Settings().database()
    assert db.backend.value == "sqlite"
    assert db.path == tmp_path / "n.db"


def test_a_sqlite_database_url_is_the_database(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_DATABASE_URL", f"sqlite:///{(tmp_path / 'u.db').as_posix()}")
    s = Settings()
    assert s.database().path == tmp_path / "u.db"
    assert s.sqlite_path == tmp_path / "u.db", "backups and attachments follow the file in use"


def test_database_url_and_sqlite_path_naming_different_files_stop_startup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "a.db"))
    monkeypatch.setenv("NOTESMCP_DATABASE_URL", f"sqlite:///{(tmp_path / 'b.db').as_posix()}")
    with pytest.raises(ConfigError, match="NOTESMCP_DATABASE_URL"):
        Settings()


def test_a_bad_database_url_stops_startup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_DATABASE_URL", "mysql://u@h/db")
    with pytest.raises(ConfigError, match="NOTESMCP_DATABASE_URL"):
        Settings()


@pytest.mark.parametrize("bad", ["0", "51"])
def test_database_pool_max_is_checked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: str
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_DATABASE_POOL_MAX", bad)
    with pytest.raises(ConfigError, match="database_pool_max"):
        Settings()


@pytest.mark.parametrize("bad", ["-1", "601"])
def test_database_handoff_wait_is_checked(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, bad: str
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_DATABASE_HANDOFF_WAIT_S", bad)
    with pytest.raises(ConfigError, match="database_handoff_wait_s"):
        Settings()


def test_database_handoff_is_off_unless_asked_for(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    assert Settings().database_handoff_wait_s == 0
    monkeypatch.setenv("NOTESMCP_DATABASE_HANDOFF_WAIT_S", "90")
    assert Settings().database_handoff_wait_s == 90
