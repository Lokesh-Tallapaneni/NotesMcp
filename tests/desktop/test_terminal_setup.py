"""``--setup`` in a terminal: the same answers as the setup screen, for a server with no browser."""

from __future__ import annotations

import asyncio
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest

from notesmcp.cache.unified import UnifiedCache
from notesmcp.desktop import terminal_setup
from notesmcp.security.password import verify_password
from notesmcp.security.settings_store import AppSettingsStore
from notesmcp.services import connect_phone

PASSWORD = "a long enough password"


@pytest.fixture
def server_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config_toml: None
) -> Iterator[Path]:
    monkeypatch.setenv("NOTESMCP_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NOTESMCP_SQLITE_PATH", str(tmp_path / "data" / "notes.db"))
    monkeypatch.delenv("NOTESMCP_MASTER_KEY", raising=False)
    monkeypatch.delenv("NOTESMCP_WEB_HOST", raising=False)

    async def addresses() -> list[str]:
        return ["192.168.1.20"]

    monkeypatch.setattr(connect_phone, "local_addresses", addresses)
    (tmp_path / "data").mkdir()
    yield tmp_path


def _answers(values: list[str]) -> tuple[list[str], object]:
    asked: list[str] = []
    queue = iter(values)

    def answer(prompt: str = "") -> str:
        asked.append(prompt)
        return next(queue)

    return asked, answer


def _run(
    inputs: list[str], secrets: list[str], *, as_service: bool = False
) -> tuple[list[str], list[str]]:
    printed: list[str] = []
    asked, input_fn = _answers(inputs)
    _secret_prompts, getpass_fn = _answers(secrets)
    terminal_setup.run_terminal_setup(
        input_fn=input_fn,  # type: ignore[arg-type]
        getpass_fn=getpass_fn,  # type: ignore[arg-type]
        out=printed.append,
        as_service=as_service,
    )
    return asked, printed


async def _password_hash(db: Path) -> str | None:
    cache = UnifiedCache(path=str(db))
    await cache.open()
    try:
        return await AppSettingsStore(cache=cache).password_hash()
    finally:
        await cache.close()


def _config(root: Path) -> dict[str, object]:
    return tomllib.loads((root / "config" / "config.toml").read_text(encoding="utf-8"))


def test_home_network_with_a_phone_key(server_dirs: Path) -> None:
    _asked, printed = _run(["2", "1"], ["too short", "too short", PASSWORD, PASSWORD])
    text = "\n".join(printed)
    assert "Password not set. Use at least 10 characters." in text
    assert _config(server_dirs) == {"web_host": "0.0.0.0", "access_mode": "home"}
    stored = asyncio.run(_password_hash(server_dirs / "data" / "notes.db"))
    assert stored is not None and verify_password(PASSWORD, stored)
    assert "Key (shown only now): nmcp_" in text
    assert "http://192.168.1.20:8765" in text
    assert (server_dirs / "config" / "master.key").exists()


def test_the_defaults_keep_it_on_this_computer_with_no_key(server_dirs: Path) -> None:
    _asked, printed = _run(["", ""], [PASSWORD, PASSWORD])
    assert _config(server_dirs) == {"web_host": "127.0.0.1", "access_mode": "local"}
    assert not any("nmcp_" in line for line in printed)


def test_internet_needs_an_https_address(
    server_dirs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(terminal_setup, "internet_options", lambda: ["tunnel"])
    asked, printed = _run(
        ["3", "http://notes.example.com", "https://notes.example.com", "2"], [PASSWORD, PASSWORD]
    )
    assert any("must be an https address" in line for line in printed)
    assert not any("own domain" in prompt for prompt in asked), "only a tunnel is offered"
    assert _config(server_dirs) == {
        "web_host": "127.0.0.1",
        "access_mode": "internet",
        "public_url": "https://notes.example.com",
        "internet_via": "tunnel",
    }
    assert any("https://notes.example.com" in line for line in printed if "Key" not in line)


def test_running_it_again_can_keep_the_password(server_dirs: Path) -> None:
    _run(["", ""], [PASSWORD, PASSWORD])
    first = asyncio.run(_password_hash(server_dirs / "data" / "notes.db"))
    asked, _printed = _run(["", "2", ""], [])
    assert asked[0].startswith("A sign-in password is set. Keep it?")
    assert asyncio.run(_password_hash(server_dirs / "data" / "notes.db")) == first
    assert _config(server_dirs)["access_mode"] == "home"


def test_inside_install_service_it_does_not_suggest_installing_the_service(
    server_dirs: Path,
) -> None:
    _asked, printed = _run(["", ""], [PASSWORD, PASSWORD], as_service=True)
    assert printed[-1].startswith("Saved to ") and "--install-service" not in printed[-1]
    _asked, printed = _run(["", "", ""], [])
    assert "--install-service" in printed[-1]


def test_an_own_domain_that_does_not_resolve_is_asked_again(
    server_dirs: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from notesmcp.services import reach

    monkeypatch.setattr(terminal_setup, "internet_options", lambda: ["domain", "tunnel"])
    monkeypatch.setattr(reach, "internet_options", lambda **_: ["domain", "tunnel"])
    seen: list[str] = []

    def resolve(host: str) -> None:
        seen.append(host)
        if host == "typo.example.com":
            raise OSError("Name or service not known")

    monkeypatch.setattr(reach, "_resolve", resolve)
    monkeypatch.setattr(reach, "ensure_caddy", lambda dest, *, info: dest / "caddy")
    _asked, printed = _run(
        ["3", "1", "https://typo.example.com", "3", "1", "https://notes.example.com", "3"],
        [PASSWORD, PASSWORD],
    )
    assert seen == ["typo.example.com", "notes.example.com"]
    assert any("typo.example.com does not resolve yet" in line for line in printed)
    assert _config(server_dirs)["internet_via"] == "domain"
    assert _config(server_dirs)["public_url"] == "https://notes.example.com"
