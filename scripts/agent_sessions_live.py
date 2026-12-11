"""Live check of agent sessions with the real runtimes on this computer (dev only, not a test).

Starts a throwaway ``notesmcp --web`` server, creates pairs of managed agents through the API and lets
each pair talk: a person asks agent A to message agent B, B's answer comes back to A, and so on. For
every pair it waits until both agents have answered two messages, prints each turn's timing, checks
that B's turns came from A (the agent's own key identifies it on loopback /mcp), then stops the pair
and checks no runtime process outlives it. Finally it stops the server with Ctrl+Break / SIGINT and
checks again.

    uv run python scripts/agent_sessions_live.py                 # claude-claude, claude-hermes, hermes-hermes
    uv run python scripts/agent_sessions_live.py claude-hermes   # one pair

Uses your signed-in runtimes (Claude Code, Hermes); each pair costs a few model calls.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1/agent-sessions"
PAIRS = {
    "claude-claude": ("claude", "claude"),
    "claude-hermes": ("claude", "hermes"),
    "hermes-hermes": ("hermes", "hermes"),
}
QUIET_S = 20  # a thread has ended when both agents stay idle this long
PAIR_TIMEOUT_S = 600
IS_WINDOWS = sys.platform == "win32"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def descendants(root: int) -> dict[int, str]:
    """Every process below ``root``, by pid, with its name."""
    if IS_WINDOWS:
        out = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_Process | Select-Object ProcessId,ParentProcessId,Name | ConvertTo-Json -Compress",
            ],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        rows = [(r["ProcessId"], r["ParentProcessId"], r["Name"]) for r in json.loads(out)]
    else:
        out = subprocess.run(
            ["ps", "-eo", "pid=,ppid=,comm="], capture_output=True, text=True, check=True
        ).stdout
        rows = [
            (int(a), int(b), c) for a, b, c in (line.split(None, 2) for line in out.splitlines())
        ]
    children: dict[int, list[tuple[int, str]]] = {}
    for pid, ppid, name in rows:
        children.setdefault(ppid, []).append((pid, name))
    found: dict[int, str] = {}
    stack = [root]
    while stack:
        for pid, name in children.get(stack.pop(), []):
            if pid not in found:
                found[pid] = name
                stack.append(pid)
    return found


def alive(pids: dict[int, str]) -> dict[int, str]:
    if not pids:
        return {}
    if IS_WINDOWS:
        out = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, check=True
        ).stdout
        running = {int(line.split('","')[1]) for line in out.splitlines() if line.count('","') >= 1}
    else:
        running = {
            int(p)
            for p in subprocess.run(
                ["ps", "-eo", "pid="], capture_output=True, text=True
            ).stdout.split()
        }
    return {pid: name for pid, name in pids.items() if pid in running}


def still_running(pids: dict[int, str], timeout: float = 30) -> dict[int, str]:
    """The processes of ``pids`` still alive after up to ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    left = alive(pids)
    while left and time.monotonic() < deadline:
        time.sleep(1)
        left = alive(left)
    return left


def wait_for(check: Any, timeout: float, what: str, every: float = 1.0) -> Any:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(every)
    raise SystemExit(f"timed out waiting for {what}")


class Server:
    def __init__(self, root: Path) -> None:
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        env = {
            **os.environ,
            "NOTESMCP_CONFIG_DIR": str(root / "config"),
            "NOTESMCP_SQLITE_PATH": str(root / "notesmcp.db"),
            "NOTESMCP_WEB_PORT": str(self.port),
            "NOTESMCP_SOURCES": "local",
            "NOTESMCP_HOOKS_DISABLED": "check_updates",
        }
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if IS_WINDOWS else 0  # type: ignore[attr-defined]
        self.log = (root / "server.log").open("w", encoding="utf-8")
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys; from notesmcp.entrypoint import main; sys.exit(main())",
                "--web",
            ],
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            creationflags=flags,
        )
        self.http = httpx.Client(base_url=self.base, headers=H, timeout=30)
        wait_for(self._up, 60, "the server to answer")
        # A venv's python.exe starts the real interpreter as a child; neither is an agent's process.
        self.own = set(descendants(self.proc.pid))

    def runtime_processes(self) -> dict[int, str]:
        """The processes the server started for agents."""
        return {
            pid: name for pid, name in descendants(self.proc.pid).items() if pid not in self.own
        }

    def _up(self) -> bool:
        if self.proc.poll() is not None:
            raise SystemExit(f"the server exited with {self.proc.returncode}; see {self.log.name}")
        try:
            return self.http.get("/healthz").status_code == 200
        except httpx.TransportError:
            return False

    def call(self, method: str, path: str, **kw: Any) -> Any:
        r = self.http.request(method, path, **kw)
        if r.status_code >= 400:
            raise SystemExit(f"{method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else None

    def stop(self) -> int:
        self.proc.send_signal(signal.CTRL_BREAK_EVENT if IS_WINDOWS else signal.SIGINT)  # type: ignore[attr-defined]
        try:
            return self.proc.wait(60)
        finally:
            self.log.close()


def turns(server: Server, agent: dict[str, Any]) -> list[dict[str, Any]]:
    return list(server.call("GET", f"{P}/{agent['id']}/turns")["items"])


def seconds(turn: dict[str, Any]) -> float:
    from datetime import datetime

    if not turn["ended_at"]:
        return -1
    return (
        datetime.fromisoformat(turn["ended_at"]) - datetime.fromisoformat(turn["started_at"])
    ).total_seconds()


def run_pair(server: Server, label: str, runtimes: tuple[str, str], workdir: Path) -> list[str]:
    problems: list[str] = []
    a_name, b_name = f"{label}-a", f"{label}-b"
    a = server.call(
        "POST", P, json={"name": a_name, "runtime": runtimes[0], "workdir": str(workdir)}
    )
    b = server.call(
        "POST", P, json={"name": b_name, "runtime": runtimes[1], "workdir": str(workdir)}
    )
    states = lambda: {v["name"]: v["state"] for v in server.call("GET", P)["items"]}  # noqa: E731
    wait_for(
        lambda: all(states().get(n) == "idle" for n in (a_name, b_name)), 180, f"{label} to start"
    )
    started = time.monotonic()
    kickoff = (
        f"Use the send_message tool to send the agent {b_name} (to_prefix {b['key_prefix']}) this question: "
        "'Name one primary colour, in one word.' Then answer me in one short sentence saying you asked."
    )
    server.call("POST", "/api/v1/agents/send", json={"to_prefix": a["key_prefix"], "body": kickoff})

    last: dict[str, Any] = {"count": -1, "since": time.monotonic()}

    def ended() -> bool:
        rows = [turns(server, x) for x in (a, b)]
        failed = [t for r in rows for t in r if t["outcome"] in ("failed", "timed_out")]
        if failed:
            raise SystemExit(
                f"{label}: a turn did not finish: {failed[0]['outcome']} {failed[0]['error']}"
            )
        done = [sum(t["outcome"] == "done" for t in r) for r in rows]
        count = sum(len(r) for r in rows)
        if count != last["count"]:
            last.update(count=count, since=time.monotonic())
        # A asked (kickoff) and heard back; B answered; then nothing more for QUIET_S.
        answered = done[0] >= 2 and done[1] >= 1
        idle = all(states().get(n) == "idle" for n in (a_name, b_name))
        return answered and idle and time.monotonic() - last["since"] >= QUIET_S

    wait_for(ended, PAIR_TIMEOUT_S, f"{label} to answer and go quiet", every=2)
    took = time.monotonic() - started - QUIET_S
    listed = {v["name"]: v for v in server.call("GET", P)["items"]}
    if any(listed[n]["paused"] for n in (a_name, b_name)):
        problems.append(f"{label}: the agents kept answering until the pair paused")
    children = server.runtime_processes()
    for agent in (a, b):
        server.call("POST", f"{P}/{agent['id']}/stop")
    for agent in (a, b):
        rows = sorted(turns(server, agent), key=lambda t: t["started_at"])
        for t in rows:
            said = t["reply"] if t["outcome"] == "done" else t["error"]
            print(
                f"  {agent['name']:<16} from {t['peer_name']:<16} {t['outcome']:<9} {seconds(t):6.1f} s"
                f"  {(said or '').strip()[:70]!r}"
            )
        if agent is b and rows and rows[0]["peer_name"] != a_name:
            problems.append(
                f"{label}: {b_name}'s first message came from {rows[0]['peer_name']}, not {a_name}"
            )
        if not any(t["reply"] for t in rows if t["outcome"] == "done"):
            problems.append(f"{label}: {agent['name']} answered but no reply arrived")
    left = still_running(children)
    if left:
        problems.append(f"{label}: still running after stop: {left}")
    for agent in (a, b):
        server.call("DELETE", f"{P}/{agent['id']}")
    print(
        f"  {label}: thread went quiet in {took:.0f} s; "
        f"{len(children)} child processes, {len(left)} left"
    )
    return problems


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    chosen = argv or list(PAIRS)
    unknown = [c for c in chosen if c not in PAIRS]
    if unknown:
        raise SystemExit(f"unknown pair {unknown[0]}; choose from {', '.join(PAIRS)}")
    root = Path(tempfile.mkdtemp(prefix="notesmcp-live-"))
    (root / "work").mkdir()
    server = Server(root)
    print(f"server {server.base} in {root}")
    problems: list[str] = []
    before: dict[int, str] = {}
    try:
        runtimes = {r["runtime"]: r for r in server.call("GET", f"{P}/runtimes")}
        for label in chosen:
            missing = [r for r in PAIRS[label] if not runtimes[r]["available"]]
            if missing:
                problems.append(f"{label}: skipped, {runtimes[missing[0]]['reason']}")
                continue
            print(f"{label}:")
            try:
                problems += run_pair(server, label, PAIRS[label], root / "work")
            except SystemExit as stopped:
                problems.append(str(stopped))
        # One agent left running, so the shutdown check has a child to look for.
        last = PAIRS[chosen[-1]][0]
        keeper = server.call(
            "POST",
            P,
            json={"name": "shutdown-check", "runtime": last, "workdir": str(root / "work")},
        )
        wait_for(
            lambda: server.call("GET", f"{P}/{keeper['id']}")["state"] == "idle",
            180,
            "the last agent to start",
        )
        before = server.runtime_processes()
    finally:
        code = server.stop()
    left = still_running(before)
    if left:
        problems.append(f"after shutdown still running: {left}")
    print(f"server stopped with {code}; {len(before)} child processes before, {len(left)} after")
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
