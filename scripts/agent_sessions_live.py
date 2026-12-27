"""Live check of agent sessions with the real runtimes on this computer (dev only, not a test).

Starts a throwaway ``notesmcp --web`` server, creates pairs of managed agents through the API and lets
each pair talk through chats: a person asks agent A, in A's direct chat, to message agent B. The pair
chat is in Approve each, so A's message must wait (B stays idle) until this script approves it; every
later agent-to-agent message is approved the same way. For every pair it checks that each agent's
answer streamed (an ``agent_progress`` event with text before the turn ended), that B's first message
came from A, that nothing failed, then stops the pair and checks no runtime process outlives it.
Finally it stops the server with Ctrl+Break / SIGINT and checks again.

    uv run python scripts/agent_sessions_live.py                 # claude-claude, claude-hermes, hermes-hermes
    uv run python scripts/agent_sessions_live.py claude-hermes   # one pair
    uv run python scripts/agent_sessions_live.py opencode-opencode claude-opencode

Uses your signed-in runtimes (Claude Code, Hermes, OpenCode); each pair costs a few model calls.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

import httpx
from cryptography.fernet import Fernet

H = {"X-Requested-With": "NotesMCP"}
P = "/api/v1/agents"
C = "/api/v1/agent-chats"
HELD_STILL_S = 15  # how long a held message must keep its recipient idle
SETTLED = {"answered", "read", "not_sent"}  # a recipient status nothing more happens to
PAIRS = {
    "claude-claude": ("claude", "claude"),
    "claude-hermes": ("claude", "hermes"),
    "hermes-hermes": ("hermes", "hermes"),
    "claude-opencode": ("claude", "opencode"),
    "opencode-opencode": ("opencode", "opencode"),
}
# Run when no pair is named; the OpenCode pairs need a provider key of their own.
DEFAULT_PAIRS = ("claude-claude", "claude-hermes", "hermes-hermes")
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
        passphrase = Fernet.generate_key().decode()
        env = {
            **os.environ,
            "NOTESMCP_MASTER_KEY": passphrase,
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
        # Adding an agent needs a sign-in, on this computer too.
        self.http.post("/settings/login", data={"passphrase": passphrase, "next": "/"})
        self.cookies = dict(self.http.cookies)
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


class Progress:
    """Collects ``agent_progress`` events from the live stream, in a thread."""

    def __init__(self, base: str, cookies: dict[str, str]) -> None:
        self.events: list[dict[str, Any]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._read, args=(base, cookies), daemon=True)
        self._thread.start()

    def _read(self, base: str, cookies: dict[str, str]) -> None:
        timeout = httpx.Timeout(10, read=None)
        events = f"{base}/api/v1/events"
        with httpx.stream("GET", events, headers=H, cookies=cookies, timeout=timeout) as r:
            kind = ""
            for line in r.iter_lines():
                if self._stop.is_set():
                    return
                if line.startswith("event: "):
                    kind = line[7:]
                elif line.startswith("data: ") and kind == "agent_progress":
                    self.events.append(json.loads(line[6:]))

    def streamed(self, agent_id: str) -> bool:
        """Whether text came for [agent_id] before one of its turns ended."""
        texts: dict[str, bool] = {}
        for e in self.events:
            if e["agent"] != agent_id:
                continue
            if e["text"] and not e["done"]:
                texts[e["turn"]] = True
            if e["done"] and texts.get(e["turn"]):
                return True
        return False

    def stop(self) -> None:
        self._stop.set()


def view(server: Server, chat_id: str) -> dict[str, Any]:
    """The chat's newest page; a pair chat has no posts until one agent first writes to the other."""
    r = server.http.get(f"/api/ui/agent-chats/{chat_id}/view")
    if r.status_code == 404:
        return {"posts": []}
    if r.status_code >= 400:
        raise SystemExit(f"GET view {chat_id} -> {r.status_code}: {r.text[:300]}")
    return dict(r.json())


def held_ids(posts: list[dict[str, Any]]) -> list[str]:
    return [r["message_id"] for p in posts if p["held"] == "approval" for r in p["recipients"]]


def run_pair(
    server: Server, label: str, runtimes: tuple[str, str], workdir: Path, progress: Progress
) -> list[str]:
    problems: list[str] = []
    a_name, b_name = f"{label}-a", f"{label}-b"
    a = server.call(
        "POST", P, json={"name": a_name, "runtime": runtimes[0], "workdir": str(workdir)}
    )
    b = server.call(
        "POST", P, json={"name": b_name, "runtime": runtimes[1], "workdir": str(workdir)}
    )

    def states() -> dict[str, str]:
        return {v["name"]: v["state"] for v in server.call("GET", P)["items"]}

    wait_for(
        lambda: all(states().get(n) == "idle" for n in (a_name, b_name)), 180, f"{label} to start"
    )
    started = time.monotonic()
    direct = f"direct:{a['key_prefix']}"
    low, high = sorted((a["key_prefix"], b["key_prefix"]))
    pair = f"pair:{low}:{high}"
    kickoff = (
        f"Use the send_message tool to send the agent {b_name} (to_prefix {b['key_prefix']}) this question: "
        "'Name one primary colour, in one word.' Then answer me in one short sentence saying you asked."
    )
    server.call("POST", f"{C}/{direct}/posts", json={"body": kickoff})

    # Approve each: A's message waits, and B must not start on it.
    first = wait_for(
        lambda: held_ids(view(server, pair)["posts"]), 300, f"{label}: A's message to wait"
    )
    still_until = time.monotonic() + HELD_STILL_S
    while time.monotonic() < still_until:
        if states().get(b_name) != "idle":
            problems.append(f"{label}: {b_name} started before its message was approved")
            break
        time.sleep(1)
    server.call("POST", f"{C}/messages/approve", json={"ids": first})
    approved = 1

    last: dict[str, Any] = {"count": -1, "since": time.monotonic()}

    def ended() -> bool:
        nonlocal approved
        posts = view(server, pair)["posts"] + view(server, direct)["posts"]
        failed = [(p, r) for p in posts for r in p["recipients"] if r["status"] == "failed"]
        if failed:
            post, who = failed[0]
            raise SystemExit(
                f"{label}: {who['name']} did not get {post['author']}'s message: {who['reason']}"
            )
        waiting = held_ids(posts)
        if waiting:
            server.call("POST", f"{C}/messages/approve", json={"ids": waiting})
            approved += 1
        count = len(posts)
        if count != last["count"]:
            last.update(count=count, since=time.monotonic())
        open_ = [r for p in posts for r in p["recipients"] if r["status"] not in SETTLED]
        idle = all(states().get(n) == "idle" for n in (a_name, b_name))
        return not open_ and idle and time.monotonic() - last["since"] >= QUIET_S

    wait_for(ended, PAIR_TIMEOUT_S, f"{label} to answer and go quiet", every=2)
    took = time.monotonic() - started - QUIET_S
    listed = {v["name"]: v for v in server.call("GET", P)["items"]}
    if any(listed[n]["paused"] for n in (a_name, b_name)):
        problems.append(f"{label}: the agents kept answering until the pair paused")
    children = server.runtime_processes()
    for agent in (a, b):
        server.call("POST", f"{P}/{agent['id']}/stop")
    pair_posts = view(server, pair)["posts"]
    for post in view(server, direct)["posts"] + pair_posts:
        to = ", ".join(f"{r['name']} {r['status']}" for r in post["recipients"])
        print(f"  {post['author']:<16} -> {to:<34} {post['body'].strip()[:60]!r}")
    if not pair_posts or pair_posts[0]["author_prefix"] != a["key_prefix"]:
        problems.append(f"{label}: the pair chat did not start with {a_name}'s message")
    if not any(p["author_prefix"] == b["key_prefix"] for p in pair_posts):
        problems.append(f"{label}: {b_name} answered but no reply arrived in the pair chat")
    for agent in (a, b):
        if not progress.streamed(agent["id"]):
            problems.append(f"{label}: no answer of {agent['name']} streamed text before it ended")
    left = still_running(children)
    if left:
        problems.append(f"{label}: still running after stop: {left}")
    for agent in (a, b):
        server.call("DELETE", f"{P}/{agent['id']}")
    print(
        f"  {label}: thread went quiet in {took:.0f} s after {approved} approvals; "
        f"{len(children)} child processes, {len(left)} left"
    )
    return problems


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    chosen = argv or list(DEFAULT_PAIRS)
    unknown = [c for c in chosen if c not in PAIRS]
    if unknown:
        raise SystemExit(f"unknown pair {unknown[0]}; choose from {', '.join(PAIRS)}")
    root = Path(tempfile.mkdtemp(prefix="notesmcp-live-"))
    (root / "work").mkdir()
    server = Server(root)
    print(f"server {server.base} in {root}")
    problems: list[str] = []
    before: dict[int, str] = {}
    progress = Progress(server.base, server.cookies)
    try:
        runtimes = {r["runtime"]: r for r in server.call("GET", f"{P}/runtimes")["items"]}
        for label in chosen:
            missing = [r for r in PAIRS[label] if not runtimes[r]["available"]]
            if missing:
                problems.append(f"{label}: skipped, {runtimes[missing[0]]['reason']}")
                continue
            print(f"{label}:")
            try:
                problems += run_pair(server, label, PAIRS[label], root / "work", progress)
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
        progress.stop()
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
