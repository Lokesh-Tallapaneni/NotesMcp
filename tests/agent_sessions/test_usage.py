from __future__ import annotations

import os
import subprocess
import sys

from notesmcp.agent_sessions.usage import Reading, UsageSampler, usage_payload


def test_a_tree_counts_its_children() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        found = UsageSampler().read_all({"me": os.getpid()})
    finally:
        child.kill()
        child.wait()
    reading = found["me"]
    assert reading.processes >= 2
    assert reading.memory_bytes > 0


def test_an_ended_process_is_left_out() -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert UsageSampler().read_all({"gone": child.pid}) == {}


def test_the_payload_sums_each_agents_conversations() -> None:
    usage = {
        "a1": {
            "direct:x": Reading(cpu_percent=12.5, memory_bytes=100, processes=2),
            "group:y": Reading(cpu_percent=2.5, memory_bytes=50, processes=1),
        }
    }
    [agent] = usage_payload(usage)
    assert (agent["agent"], agent["cpu_percent"], agent["memory_bytes"]) == ("a1", 15.0, 150)
    assert [c["chat"] for c in agent["conversations"]] == ["direct:x", "group:y"]  # type: ignore[index]
