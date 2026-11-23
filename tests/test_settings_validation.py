"""Regression test for finding 7: Settings env-var validation is schema-driven.

Each source's ``CREDENTIAL_SCHEMA`` is the single source of truth for which
``NOTESMCP_*`` env vars must be set when ``storage_backend`` selects that source.
This test asserts the generated validator names every required env var (one row
per (backend, env_var)) and that a happy-path env set instantiates ``Settings``
cleanly for every backend.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from pydantic import ValidationError

from notesmcp.config import Settings

# Required-env-var sets per backend, sourced from each source's CREDENTIAL_SCHEMA.
# Values are throwaway strings — the validator only checks presence.
_REQUIRED_ENV: dict[str, dict[str, str]] = {
    "github": {
        "NOTESMCP_GITHUB_TOKEN": "ghp_test",
        "NOTESMCP_GITHUB_LOGIN": "octocat",
        "NOTESMCP_GITHUB_OWNERS": "octocat",
    },
    "todoist": {
        "NOTESMCP_TODOIST_TOKEN": "td_test",
        "NOTESMCP_TODOIST_USER_ID": "42",
    },
    "azure": {
        "NOTESMCP_AZURE_ORG": "myorg",
        "NOTESMCP_AZURE_PROJECT": "myproj",
        "NOTESMCP_AZURE_TOKEN": "pat_test",
        "NOTESMCP_AZURE_UPN": "user@org",
    },
    "notion": {
        "NOTESMCP_NOTION_TOKEN": "secret_test",
        "NOTESMCP_NOTION_DATABASE_ID": "db_test",
        "NOTESMCP_NOTION_USER_ID": "user_test",
    },
    "dropbox": {
        "NOTESMCP_DROPBOX_APP_KEY": "key_test",
        "NOTESMCP_DROPBOX_APP_SECRET": "secret_test",
        "NOTESMCP_DROPBOX_REFRESH_TOKEN": "refresh_test",
    },
    "s3": {
        "NOTESMCP_S3_BUCKET": "my-bucket",
        "NOTESMCP_S3_REGION": "us-east-1",
        "NOTESMCP_S3_ACCESS_KEY_ID": "AKIATEST",
        "NOTESMCP_S3_SECRET_ACCESS_KEY": "secret_test",
    },
    "gdrive": {
        "NOTESMCP_GDRIVE_CLIENT_ID": "client_test",
        "NOTESMCP_GDRIVE_CLIENT_SECRET": "secret_test",
        "NOTESMCP_GDRIVE_REFRESH_TOKEN": "refresh_test",
        "NOTESMCP_GDRIVE_FILE_ID": "file_test",
    },
}


def _clear_notesmcp_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in list(os.environ):
        if key.startswith("NOTESMCP_"):
            monkeypatch.delenv(key, raising=False)


def _missing_env_param_ids() -> list[pytest.param]:
    params: list[pytest.param] = []
    for backend, required in _REQUIRED_ENV.items():
        for env_var in required:
            params.append(pytest.param(backend, env_var, id=f"{backend}-{env_var}"))
    return params


@pytest.mark.parametrize(("backend", "missing_env"), _missing_env_param_ids())
def test_missing_required_env_var_raises(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend: str,
    missing_env: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", backend)
    for key, value in _REQUIRED_ENV[backend].items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv(missing_env, raising=False)

    with pytest.raises(ValidationError, match=missing_env):
        Settings()


@pytest.mark.parametrize("backend", list(_REQUIRED_ENV))
def test_happy_path_loads_with_all_required_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    backend: str,
) -> None:
    monkeypatch.chdir(tmp_path)
    _clear_notesmcp_env(monkeypatch)
    monkeypatch.setenv("NOTESMCP_STORAGE_BACKEND", backend)
    for key, value in _REQUIRED_ENV[backend].items():
        monkeypatch.setenv(key, value)

    s = Settings()
    assert s.storage_backend == backend
