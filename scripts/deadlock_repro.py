"""Minimal reproducer for the alleged 22-call deadlock on Windows.
Spawns notesmcp, hammers add_item, prints each call's latency."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time


def main() -> int:
    db = os.path.expandvars(r"%TEMP%\notesmcp-deadlock-repro.db")
    for ext in ("", "-wal", "-shm"):
        try:
            os.remove(db + ext)
        except OSError:
            pass

    env = {**os.environ, "NOTESMCP_SQLITE_PATH": db}
    p = subprocess.Popen(
        ["notesmcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        bufsize=1,  # line buffered
        env=env,
    )
    assert p.stdin is not None and p.stdout is not None

    def send(o: dict) -> None:
        assert p.stdin is not None
        p.stdin.write(json.dumps(o) + "\n")
        p.stdin.flush()

    def recv() -> str:
        assert p.stdout is not None
        return p.stdout.readline()

    print("starting handshake", flush=True)
    send(
        {
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "repro", "version": "0"},
            },
        }
    )
    init_resp = recv()
    print(f"init ok: {init_resp[:80]}", flush=True)
    send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    try:
        for i in range(50):
            t0 = time.time()
            send(
                {
                    "jsonrpc": "2.0",
                    "id": i + 1,
                    "method": "tools/call",
                    "params": {"name": "add_item", "arguments": {"title": f"item-{i}"}},
                }
            )
            line = recv()
            dt = time.time() - t0
            if not line:
                print(f"call #{i + 1}: EMPTY RESPONSE after {dt:.2f}s", flush=True)
                return 1
            obj = json.loads(line)
            if "error" in obj:
                print(f"call #{i + 1}: PROTOCOL ERROR: {obj['error']}", flush=True)
                return 1
            is_err = obj.get("result", {}).get("isError")
            if is_err:
                content = obj["result"].get("content", [])
                print(f"call #{i + 1}: isError content={content!r}", flush=True)
                return 1
            print(f"call #{i + 1}: ok ({dt * 1000:.0f}ms)", flush=True)
        print("50 calls completed without deadlock", flush=True)
        return 0
    finally:
        assert p.stdin is not None
        p.stdin.close()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()
        for ext in ("", "-wal", "-shm"):
            try:
                os.remove(db + ext)
            except OSError:
                pass


if __name__ == "__main__":
    sys.exit(main())
