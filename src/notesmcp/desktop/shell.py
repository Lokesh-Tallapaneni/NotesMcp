"""The desktop app: the server on a thread, a window on the main thread, and a tray icon.

Closing the window only hides it; Quit (tray, or a later ``--quit``) stops the server. When no
window can be shown (no web engine), the default browser opens the same address instead.
"""

from __future__ import annotations

import logging
import secrets
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path
from typing import Any, Final
from urllib.parse import quote

import httpx

from notesmcp.config import Settings
from notesmcp.config_file import update_config_toml
from notesmcp.desktop import autostart, uninstall
from notesmcp.desktop.icon import draw_mark
from notesmcp.desktop.instance import InstanceLock, hand_over
from notesmcp.desktop.ports import next_free_port
from notesmcp.desktop.server_thread import ServerThread
from notesmcp.desktop.updates import install_pending_update, make_updater

logger = logging.getLogger(__name__)

APP_NAME: Final[str] = "NotesMCP"
_WINDOW_SIZE: Final[tuple[int, int]] = (1200, 800)
_WINDOW_MIN: Final[tuple[int, int]] = (480, 600)
_LEFT_SHOWN: Final = 10


def settings_with_a_free_port(settings: Settings) -> Settings:
    """The settings, moved to the next free port (and saved) when another program holds ours."""
    port = next_free_port(settings.web_host, settings.web_port)
    if port == settings.web_port:
        return settings
    update_config_toml({"web_port": port})
    logger.warning("desktop_port_moved", extra={"from_port": settings.web_port, "to_port": port})
    return settings.model_copy(update={"web_port": port})


class DesktopApp:
    """One run of the desktop app: what the tray, the window and the control routes act on."""

    def __init__(self, lock: InstanceLock, settings: Settings, *, background: bool) -> None:
        self.background = background
        self.token = secrets.token_urlsafe(24)
        self.quitting = threading.Event()
        self._lock = lock
        self._settings = settings
        self._setup_token = ""
        self._window: Any = None
        self._tray: Any = None
        self.server = ServerThread(settings, configure_app=self.attach)

    def start(self) -> None:
        port = self.server.start()
        self._lock.write_runtime(port=port, token=self.token)
        logger.info("desktop_started", extra={"port": port, "background": self.background})

    def attach(self, app: Any) -> None:
        """Give the web app the desktop controls (``/desktop/*``, restart, sign-in)."""
        app.state.desktop_token = self.token
        app.state.desktop_show = self.show
        app.state.desktop_quit = self.quit
        app.state.desktop_restart = self.restart
        app.state.desktop_autostart = autostart.autostart_enabled
        app.state.desktop_set_autostart = self._set_autostart
        app.state.desktop_uninstall = self.uninstall
        self._setup_token = str(app.state.get("setup_token") or "")
        app.state.service.updates = make_updater(
            headless=False, on_exit=self.quit, apply_hour=self._settings.update_hour
        )

    def _set_autostart(self, enabled: bool) -> None:
        autostart.set_autostart(enabled, command=autostart.launch_command())

    def first_path(self) -> str:
        """Setup (password, who can reach, sign-in) on a first run, else the start page."""
        if not self._setup_token:
            return "/"
        setup = f"/setup?token={self._setup_token}"
        try:
            answer = httpx.get(self.server.url + setup, follow_redirects=False, timeout=10.0)
        except httpx.HTTPError:
            return "/"
        return setup if answer.status_code == 200 else "/"

    def show(self, path: str = "/") -> None:
        if self._window is None:
            webbrowser.open(self.server.url + path)
            return
        if path != "/":
            self._window.load_url(self.server.url + path)
        self._window.show()
        self._window.restore()

    def restart(self) -> None:
        """Restart the server with the saved settings (who can reach it changed)."""
        self.server.stop()
        previous = self._settings
        try:
            settings = settings_with_a_free_port(Settings())
            self.server = ServerThread(settings, configure_app=self.attach)
            self.start()
            self._settings = settings
            path = "/settings?tab=network"
        except Exception as exc:  # keep the app usable: go back to what last worked, and say why
            logger.exception("desktop_restart_failed")
            self.server = ServerThread(previous, configure_app=self.attach)
            self.start()
            path = "/settings?tab=network&restart_error=" + quote(str(exc))
        if self._window is not None:
            self._window.load_url(self.server.url + path)

    def uninstall(self, delete_data: bool) -> None:
        """Stop the server, delete the data when asked, start the system uninstaller and quit."""
        try:
            self.server.stop()
            self._lock.release()  # the lock file is one of the files to delete
            if delete_data and (left := uninstall.delete_data(self._settings)):
                self._tell_what_stayed(left)
            uninstall.start_system_uninstaller()
        except Exception:  # the server is gone either way: quit rather than hang without one
            logger.exception("desktop_uninstall_failed")
        finally:
            self.quit()

    def _tell_what_stayed(self, left: list[Path]) -> None:
        """Private files are still here, so the person hears it before the program goes."""
        if self._window is None:
            return  # each one is in the log
        shown = [str(p) for p in left[:_LEFT_SHOWN]]
        if len(left) > len(shown):
            shown.append(f"and {len(left) - len(shown)} more: {_whole_list(left)}")
        self._window.show()
        self._window.create_confirmation_dialog(
            "Some of your data is still here",
            "NotesMCP could not delete these, so delete them yourself:\n\n" + "\n".join(shown),
        )

    def quit(self) -> None:
        self.quitting.set()
        if self._tray is not None:
            self._tray.stop()
        if self._window is not None:
            self._window.destroy()

    def run(self) -> None:
        """Run the window and tray until Quit; falls back to the browser when there is no GUI."""
        try:
            import webview
        except Exception as exc:  # a missing web engine is reported once, then the browser opens
            self._browser_fallback(exc)
            return
        self._window = webview.create_window(
            APP_NAME,
            self.server.url + self.first_path(),
            width=_WINDOW_SIZE[0],
            height=_WINDOW_SIZE[1],
            min_size=_WINDOW_MIN,
            hidden=self.background,
        )
        self._window.events.closing += self._on_closing
        try:
            webview.start(self._start_tray, private_mode=False)
        except Exception as exc:
            self._window = None
            self._browser_fallback(exc)

    def _on_closing(self) -> bool:
        if self.quitting.is_set():
            return True
        self._window.hide()
        return False

    def _start_tray(self) -> None:
        try:
            import pystray
        except Exception:
            logger.warning("desktop_no_tray", exc_info=True)
            return
        menu = pystray.Menu(
            pystray.MenuItem(f"Open {APP_NAME}", lambda: self.show(), default=True),
            pystray.MenuItem("Settings", lambda: self.show("/settings")),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit", lambda: self.quit()),
        )
        self._tray = pystray.Icon(APP_NAME, draw_mark(64), APP_NAME, menu)
        self._tray.run_detached()

    def _browser_fallback(self, reason: BaseException) -> None:
        logger.warning("desktop_browser_fallback", extra={"reason": repr(reason)})
        print(f"{APP_NAME} could not open its own window ({reason}); using your browser instead.")
        print(f"{APP_NAME} is at {self.server.url}. Close this window or press Ctrl+C to stop it.")
        if not self.background:
            webbrowser.open(self.server.url)
        try:
            self.quitting.wait()
        except KeyboardInterrupt:
            self.quitting.set()


def _whole_list(left: list[Path]) -> str:
    """Every path in a file outside the folders just cleaned, and where it is."""
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", prefix="notesmcp-not-deleted-", suffix=".txt", delete=False
        ) as listed:
            listed.write("\n".join(map(str, left)) + "\n")
    except OSError as exc:
        logger.warning("uninstall: could not write the list of what stayed: %s", exc)
        return "\n".join(map(str, left[_LEFT_SHOWN:]))
    return f"the whole list is in {listed.name}"


def report_start_failure(exc: BaseException) -> None:
    """Say why NotesMCP did not start: in a message box when there is no console to read."""
    logger.error("desktop_start_failed", exc_info=exc)
    message = f"{APP_NAME} could not start.\n\n{exc}"
    if sys.platform == "win32" and (sys.stderr is None or getattr(sys, "frozen", False)):
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, APP_NAME, 0x10)  # MB_ICONERROR
        return
    print(message, file=sys.stderr)


def run_desktop(*, background: bool = False) -> int:
    """Start the desktop app, or show the one already running; the process exit code."""
    settings = Settings()
    folder = settings.sqlite_path.parent
    lock = InstanceLock.acquire(folder)
    if lock is None:
        if hand_over(folder):
            return 0
        print(f"{APP_NAME} is already running but did not answer. Quit it and try again.")
        return 1
    try:
        if install_pending_update(headless=False, apply_hour=settings.update_hour):
            return 0  # Velopack installs it once this process has exited, then starts it
        desktop = DesktopApp(lock, settings_with_a_free_port(settings), background=background)
        try:
            desktop.start()
        except Exception as exc:
            report_start_failure(exc)
            return 1
        try:
            desktop.run()
        finally:
            desktop.server.stop()
    finally:
        lock.release()
    return 0


__all__ = ["DesktopApp", "run_desktop", "settings_with_a_free_port"]
