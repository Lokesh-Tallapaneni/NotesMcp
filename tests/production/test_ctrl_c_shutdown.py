"""One Ctrl+C stops `notesmcp --web` and leaves no SQLite thread holding the process."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from tests.production.test_bind_failure import _env, _free_port

# Waits for /healthz, then delivers SIGINT to the process the way a Ctrl+C in the terminal does.
_PRESS_CTRL_C_ONCE_SERVING = """
import os, signal, threading, time, urllib.request
from notesmcp import entrypoint

def press() -> None:
    url = f"http://127.0.0.1:{os.environ['NOTESMCP_WEB_PORT']}/healthz"
    for _ in range(160):
        try:
            urllib.request.urlopen(url, timeout=2).close()
            break
        except OSError:
            time.sleep(0.25)
    signal.raise_signal(signal.SIGINT)

threading.Thread(target=press, daemon=True).start()
entrypoint.main(["--web"])
"""


def test_one_ctrl_c_stops_the_web_server_without_a_traceback(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-c", _PRESS_CTRL_C_ONCE_SERVING],
        env=_env(tmp_path, _free_port()),
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert "Traceback" not in done.stderr
