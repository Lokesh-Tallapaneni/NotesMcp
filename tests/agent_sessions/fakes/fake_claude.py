"""A stand-in for ``claude -p --input-format stream-json``: one process, many turns.

Each user message picks a behaviour: ``SILENT`` never answers, ``ERROR`` ends the turn with an
error, ``CRASH`` exits, ``SPAWN`` starts a sleeping child and answers with its pid,
``SEND:<prefix>`` reports a send_message tool call to that prefix, anything else is echoed as
``<turn>:<text>``. ``FAKE_ARGV_FILE`` records the arguments; ``FAKE_GARBAGE`` prints junk first.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time


def emit(event: dict[str, object]) -> None:
    sys.stdout.write(json.dumps(event) + "\n")
    sys.stdout.flush()


def main() -> None:
    argv = sys.argv[1:]
    if os.environ.get("FAKE_ARGV_FILE"):
        with open(os.environ["FAKE_ARGV_FILE"], "a", encoding="utf-8") as f:
            f.write(json.dumps(argv) + "\n")
    session = argv[argv.index("--resume") + 1] if "--resume" in argv else "fake-session-1"
    if os.environ.get("FAKE_GARBAGE"):
        sys.stdout.write("not json at all\n")
        sys.stdout.buffer.write(b"\xff\xfe broken bytes\n")
        sys.stdout.flush()
    emit({"type": "system", "subtype": "init", "session_id": session})
    turn = 0
    for line in sys.stdin:
        message = json.loads(line)
        text = message["message"]["content"]
        turn += 1
        if text == "SILENT":
            time.sleep(3600)
        if text == "CRASH":
            sys.exit(3)
        if text == "ERROR":
            emit(
                {"type": "result", "subtype": "error", "is_error": True, "result": "model refused"}
            )
            continue
        if text == "SPAWN":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3600)"])
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": str(child.pid), "session_id": session})  # fmt: skip
            continue
        if text.startswith("SEND:"):
            emit({"type": "assistant", "message": {"content": [{
                "type": "tool_use", "name": "mcp__notesmcp__send_message",
                "input": {"to": text[5:], "body": "hi"}}]}})  # fmt: skip
            emit({"type": "result", "subtype": "success", "is_error": False, "result": "sent"})
            continue
        emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "..."}]}})
        emit({"type": "result", "subtype": "success", "is_error": False,
              "result": f"{turn}:{text}", "session_id": session})  # fmt: skip


if __name__ == "__main__":
    main()
