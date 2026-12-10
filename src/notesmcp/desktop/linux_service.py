"""``--install-service`` and ``--uninstall-service``: NotesMCP as a systemd service on Linux.

As root it does every step in one command (so there is no order to get wrong): a ``notesmcp``
user, the AppImage in ``/opt/notesmcp`` owned by that user (so updates can replace it without
root), the data in ``/var/lib/notesmcp``, the setup questions, and a system unit. Without root it
writes a user unit with lingering and keeps the normal per-user folders.
"""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final, Protocol

from notesmcp.config import Settings
from notesmcp.core.errors import ConfigError
from notesmcp.desktop import uninstall
from notesmcp.desktop.terminal_setup import run_terminal_setup
from notesmcp.services.reach import SERVICE_ENV

SERVICE: Final[str] = "notesmcp"
SERVICE_USER: Final[str] = "notesmcp"
_OPT: Final[PurePosixPath] = PurePosixPath("/opt/notesmcp")
_VAR_LIB: Final[PurePosixPath] = PurePosixPath("/var/lib/notesmcp")
_SYSTEM_UNIT: Final[PurePosixPath] = PurePosixPath("/etc/systemd/system/notesmcp.service")


class Run(Protocol):
    def __call__(self, command: list[str], *, check: bool = True) -> int: ...


def _run(command: list[str], *, check: bool = True) -> int:
    return subprocess.run(command, check=check).returncode


def _login_name() -> str:
    return getpass.getuser()


def _user_exists(name: str) -> bool:
    if sys.platform == "win32":
        return False
    import pwd

    try:
        pwd.getpwnam(name)
    except KeyError:
        return False
    return True


def _setup_for_service() -> None:
    run_terminal_setup(as_service=True)


@dataclass(frozen=True, slots=True)
class ServiceLayout:
    """Where the service's files go; paths as the service sees them."""

    system: bool
    appimage: PurePosixPath
    unit_path: PurePosixPath
    # The data folder of a system service (config and database); None keeps the user's folders.
    data_dir: PurePosixPath | None = None
    user: str | None = None


def system_layout() -> ServiceLayout:
    return ServiceLayout(
        system=True,
        appimage=_OPT / "NotesMCP.AppImage",
        unit_path=_SYSTEM_UNIT,
        data_dir=_VAR_LIB,
        user=SERVICE_USER,
    )


def user_layout(appimage: PurePosixPath, home: PurePosixPath) -> ServiceLayout:
    return ServiceLayout(
        system=False,
        appimage=appimage,
        unit_path=home / ".config/systemd/user/notesmcp.service",
    )


def render_unit(layout: ServiceLayout) -> str:
    """The systemd unit; ``--serve`` restarts always, and runs without FUSE."""
    service = ["Type=simple"]
    if layout.user:
        service += [
            f"User={layout.user}",
            f"Group={layout.user}",
            # Ports 80 and 443 for an own domain (Caddy, a child, inherits it); nothing more.
            "AmbientCapabilities=CAP_NET_BIND_SERVICE",
            f"Environment={SERVICE_ENV}=system",
        ]
    if layout.data_dir is not None:
        service += [
            f"Environment=NOTESMCP_CONFIG_DIR={layout.data_dir}",
            f"Environment=NOTESMCP_SQLITE_PATH={layout.data_dir / 'notes.db'}",
        ]
    service += [
        # Servers often have no FUSE; the AppImage then unpacks itself to a temporary folder.
        "Environment=APPIMAGE_EXTRACT_AND_RUN=1",
        f"ExecStart={layout.appimage} --serve",
        "Restart=always",
        "RestartSec=3",
    ]
    wanted = "multi-user.target" if layout.system else "default.target"
    return (
        "[Unit]\nDescription=NotesMCP\n"
        "After=network-online.target\nWants=network-online.target\n\n"
        "[Service]\n" + "\n".join(service) + "\n\n"
        f"[Install]\nWantedBy={wanted}\n"
    )


def _on_disk(prefix: Path, path: PurePosixPath) -> Path:
    """``path`` under ``prefix`` (``/`` on a real machine, a folder in tests)."""
    return prefix.joinpath(*path.parts[1:])


@contextmanager
def _env(values: dict[str, str]) -> Iterator[None]:
    saved = {k: os.environ.get(k) for k in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, old in saved.items():
            if old is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = old


def _require_systemd(run: Run) -> None:
    try:
        run(["systemctl", "--version"])
    except (OSError, subprocess.CalledProcessError) as exc:
        raise ConfigError(
            "running NotesMCP as a service needs systemd, which was not found"
        ) from exc


def _systemctl(system: bool, *args: str) -> list[str]:
    return ["systemctl", *([] if system else ["--user"]), *args]


def install_service(
    *,
    root: bool,
    appimage: Path | None,
    run: Run = _run,
    setup: Callable[[], None] = _setup_for_service,
    prefix: Path = Path("/"),
    home: PurePosixPath | None = None,
    user_exists: Callable[[str], bool] = _user_exists,
) -> list[str]:
    """Install and start the service; the lines say what was done."""
    if appimage is None or not appimage.is_file():
        raise ConfigError(
            "--install-service copies the program it runs. Run it from the NotesMCP AppImage."
        )
    _require_systemd(run)
    done: list[str] = []
    if root:
        layout = system_layout()
        assert layout.data_dir is not None
        if not user_exists(SERVICE_USER):
            run(
                [
                    "useradd",
                    "--system",
                    "--home-dir",
                    str(layout.data_dir),
                    "--no-create-home",
                    "--shell",
                    "/usr/sbin/nologin",
                    SERVICE_USER,
                ]
            )
            done.append(f"Made the user {SERVICE_USER}.")
        target = _on_disk(prefix, layout.appimage)
        target.parent.mkdir(parents=True, exist_ok=True)
        if appimage.resolve() != target.resolve():
            shutil.copy2(appimage, target)
        target.chmod(0o755)
        done.append(f"Copied the program to {layout.appimage}.")
        _on_disk(prefix, layout.data_dir).mkdir(parents=True, exist_ok=True)
        with _env(
            {
                "NOTESMCP_CONFIG_DIR": str(layout.data_dir),
                "NOTESMCP_SQLITE_PATH": str(layout.data_dir / "notes.db"),
            }
        ):
            setup()
        # The answers were written as root; the service reads and updates them as its own user.
        run(["chown", "-R", f"{SERVICE_USER}:{SERVICE_USER}", str(_OPT), str(layout.data_dir)])
        done.append(f"Your data is in {layout.data_dir}.")
    else:
        layout = user_layout(
            PurePosixPath(appimage.resolve().as_posix()),
            home or PurePosixPath(Path.home().as_posix()),
        )
        setup()
    unit = _on_disk(prefix, layout.unit_path)
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(render_unit(layout), encoding="utf-8")
    run(_systemctl(layout.system, "daemon-reload"))
    run(_systemctl(layout.system, "enable", SERVICE))
    run(_systemctl(layout.system, "restart", SERVICE))
    if not layout.system:
        # Without lingering a user's services stop when they log out.
        run(["loginctl", "enable-linger", _login_name()])
        done.append(f"NotesMCP runs as a service: systemctl --user status {SERVICE}")
    else:
        done.append(f"NotesMCP runs as a service: systemctl status {SERVICE}")
    return done


def uninstall_service(
    *,
    root: bool,
    delete_data: bool,
    run: Run = _run,
    prefix: Path = Path("/"),
    home: PurePosixPath | None = None,
    user_exists: Callable[[str], bool] = _user_exists,
) -> list[str]:
    """Stop and remove the service; the data stays unless ``delete_data``."""
    done: list[str] = []
    home = home or PurePosixPath(Path.home().as_posix())
    layout = system_layout() if root else user_layout(PurePosixPath("/"), home)
    unit = _on_disk(prefix, layout.unit_path)
    if unit.exists():
        run(_systemctl(layout.system, "disable", "--now", SERVICE), check=False)
        unit.unlink()
        run(_systemctl(layout.system, "daemon-reload"))
        done.append("Stopped and removed the service.")
    else:
        done.append("No NotesMCP service was installed.")
    if root:
        if user_exists(SERVICE_USER):
            run(["userdel", SERVICE_USER])
        shutil.rmtree(_on_disk(prefix, _OPT), ignore_errors=True)
        data = _on_disk(prefix, _VAR_LIB)
        if delete_data:
            shutil.rmtree(data, ignore_errors=True)
            done.append(f"Deleted {_VAR_LIB}.")
        else:
            done.append(f"Your data is kept in {_VAR_LIB}; --delete-data removes it.")
    elif delete_data:
        left = uninstall.delete_data(Settings())
        done.append("Deleted your notes and settings." if not left else f"Could not delete: {left}")
    return done


__all__ = [
    "ServiceLayout",
    "install_service",
    "render_unit",
    "system_layout",
    "uninstall_service",
    "user_layout",
]
