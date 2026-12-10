"""``--install-service`` / ``--uninstall-service``: one command sets up or removes the service."""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath

import pytest

from notesmcp.core.errors import ConfigError
from notesmcp.desktop import linux_service
from notesmcp.desktop.linux_service import (
    install_service,
    render_unit,
    system_layout,
    uninstall_service,
    user_layout,
)

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="systemd services are Linux only")


def test_the_system_unit_runs_as_its_own_user_with_its_data_in_var_lib() -> None:
    unit = render_unit(system_layout())
    assert "User=notesmcp\nGroup=notesmcp\n" in unit
    assert "AmbientCapabilities=CAP_NET_BIND_SERVICE\n" in unit, "Caddy may open 80 and 443"
    assert "Environment=NOTESMCP_SERVICE=system\n" in unit
    assert "ExecStart=/opt/notesmcp/NotesMCP.AppImage --serve\n" in unit
    assert "Environment=NOTESMCP_CONFIG_DIR=/var/lib/notesmcp\n" in unit
    assert "Environment=NOTESMCP_SQLITE_PATH=/var/lib/notesmcp/notes.db\n" in unit
    assert "Environment=APPIMAGE_EXTRACT_AND_RUN=1\n" in unit
    assert "Restart=always\n" in unit and "WantedBy=multi-user.target\n" in unit


def test_the_user_unit_keeps_the_normal_folders() -> None:
    layout = user_layout(
        PurePosixPath("/home/USER/Apps/NotesMCP.AppImage"), PurePosixPath("/home/USER")
    )
    unit = render_unit(layout)
    assert "User=" not in unit and "NOTESMCP_CONFIG_DIR" not in unit
    assert "AmbientCapabilities" not in unit and "NOTESMCP_SERVICE" not in unit
    assert "ExecStart=/home/USER/Apps/NotesMCP.AppImage --serve\n" in unit
    assert "WantedBy=default.target\n" in unit
    assert layout.unit_path == PurePosixPath("/home/USER/.config/systemd/user/notesmcp.service")


@pytest.fixture
def machine(tmp_path: Path) -> tuple[Path, Path, list[list[str]]]:
    image = tmp_path / "Downloads" / "NotesMCP.AppImage"
    image.parent.mkdir()
    image.write_bytes(b"appimage")
    return tmp_path / "root", image, []


def _runner(commands: list[list[str]]):  # type: ignore[no-untyped-def]
    def run(command: list[str], *, check: bool = True) -> int:
        commands.append(command)
        return 0

    return run


def _no_user(name: str) -> bool:
    return False


def _has_user(name: str) -> bool:
    return True


def test_a_root_install_does_every_step(
    machine: tuple[Path, Path, list[list[str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, image, commands = machine
    seen: dict[str, str] = {}

    def setup() -> None:
        import os

        seen["config"] = os.environ["NOTESMCP_CONFIG_DIR"]
        seen["db"] = os.environ["NOTESMCP_SQLITE_PATH"]

    done = install_service(
        root=True,
        appimage=image,
        run=_runner(commands),
        setup=setup,
        prefix=root,
        user_exists=_no_user,
    )
    assert (root / "opt/notesmcp/NotesMCP.AppImage").read_bytes() == b"appimage"
    assert (root / "var/lib/notesmcp").is_dir()
    unit = (root / "etc/systemd/system/notesmcp.service").read_text(encoding="utf-8")
    assert unit == render_unit(system_layout())
    assert seen == {"config": "/var/lib/notesmcp", "db": "/var/lib/notesmcp/notes.db"}
    assert commands == [
        ["systemctl", "--version"],
        [
            "useradd",
            "--system",
            "--home-dir",
            "/var/lib/notesmcp",
            "--no-create-home",
            "--shell",
            "/usr/sbin/nologin",
            "notesmcp",
        ],
        ["chown", "-R", "notesmcp:notesmcp", "/opt/notesmcp", "/var/lib/notesmcp"],
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "notesmcp"],
        ["systemctl", "restart", "notesmcp"],
    ]
    assert done[-1] == "NotesMCP runs as a service: systemctl status notesmcp"


def test_installing_again_keeps_the_user_and_restarts_on_the_new_copy(
    machine: tuple[Path, Path, list[list[str]]],
) -> None:
    root, image, commands = machine
    install_service(
        root=True,
        appimage=image,
        run=_runner(commands),
        setup=lambda: None,
        prefix=root,
        user_exists=_has_user,
    )
    assert not any(c[0] == "useradd" for c in commands)
    assert commands[-1] == ["systemctl", "restart", "notesmcp"]


def test_a_user_install_lingers_so_it_runs_without_a_login(
    machine: tuple[Path, Path, list[list[str]]], monkeypatch: pytest.MonkeyPatch
) -> None:
    root, image, commands = machine
    monkeypatch.setattr(linux_service, "_login_name", lambda: "sam")
    install_service(
        root=False,
        appimage=image,
        run=_runner(commands),
        setup=lambda: None,
        prefix=root,
        home=PurePosixPath("/home/USER"),
    )
    unit = (root / "home/USER/.config/systemd/user/notesmcp.service").read_text(encoding="utf-8")
    assert f"ExecStart={image.as_posix()} --serve" in unit
    assert commands[1:] == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "notesmcp"],
        ["systemctl", "--user", "restart", "notesmcp"],
        ["loginctl", "enable-linger", "sam"],
    ]


def test_uninstall_keeps_var_lib_unless_asked(
    machine: tuple[Path, Path, list[list[str]]],
) -> None:
    root, image, commands = machine
    install_service(
        root=True,
        appimage=image,
        run=_runner(commands),
        setup=lambda: None,
        prefix=root,
        user_exists=_no_user,
    )
    (root / "var/lib/notesmcp/notes.db").write_bytes(b"db")
    commands.clear()
    kept = uninstall_service(
        root=True, delete_data=False, run=_runner(commands), prefix=root, user_exists=_has_user
    )
    assert not (root / "etc/systemd/system/notesmcp.service").exists()
    assert not (root / "opt/notesmcp").exists()
    assert (root / "var/lib/notesmcp/notes.db").exists()
    assert kept[-1] == "Your data is kept in /var/lib/notesmcp; --delete-data removes it."
    assert commands == [
        ["systemctl", "disable", "--now", "notesmcp"],
        ["systemctl", "daemon-reload"],
        ["userdel", "notesmcp"],
    ]
    again: list[list[str]] = []
    done = uninstall_service(
        root=True, delete_data=True, run=_runner(again), prefix=root, user_exists=_no_user
    )
    assert done[0] == "No NotesMCP service was installed." and again == []
    assert not (root / "var/lib/notesmcp").exists()


def test_installing_needs_the_appimage(machine: tuple[Path, Path, list[list[str]]]) -> None:
    root, _image, commands = machine
    with pytest.raises(ConfigError, match="Run it from the NotesMCP AppImage"):
        install_service(
            root=True, appimage=None, run=_runner(commands), setup=lambda: None, prefix=root
        )


def test_no_systemd_is_said_plainly(machine: tuple[Path, Path, list[list[str]]]) -> None:
    root, image, _commands = machine

    def run(command: list[str], *, check: bool = True) -> int:
        raise FileNotFoundError(command[0])

    with pytest.raises(ConfigError, match="needs systemd"):
        install_service(root=True, appimage=image, run=run, setup=lambda: None, prefix=root)
