"""CPU and memory of each running conversation: its session's process and every child of it."""

from __future__ import annotations

from dataclasses import dataclass

import psutil


@dataclass(frozen=True, slots=True)
class Reading:
    # Percent of one CPU core, summed over the tree (so above 100 on several cores).
    cpu_percent: float
    memory_bytes: int
    processes: int


class UsageSampler:
    """Reads process trees; keeps each process between reads, as CPU use is measured since the
    previous read of that same process (the first read of a process counts as 0)."""

    def __init__(self) -> None:
        self._known: dict[int, psutil.Process] = {}

    def read_all(self, roots: dict[str, int]) -> dict[str, Reading]:
        """Each named tree now (a tree whose root ended is left out); forgets the processes
        that are in none of them."""
        seen: set[int] = set()
        found: dict[str, Reading] = {}
        for key, pid in roots.items():
            reading = self._read(pid, seen)
            if reading is not None:
                found[key] = reading
        for pid in set(self._known) - seen:
            del self._known[pid]
        return found

    def _read(self, pid: int, seen: set[int]) -> Reading | None:
        try:
            root = self._known.get(pid) or psutil.Process(pid)
            tree = [root, *root.children(recursive=True)]
        except psutil.Error:
            return None
        cpu = 0.0
        memory = 0
        counted = 0
        for proc in tree:
            known = self._known.setdefault(proc.pid, proc)
            try:
                with known.oneshot():
                    cpu += known.cpu_percent(None)
                    memory += known.memory_info().rss
            except psutil.Error:
                # A child that ended between listing and reading is simply not counted.
                continue
            seen.add(proc.pid)
            counted += 1
        return Reading(cpu_percent=round(cpu, 1), memory_bytes=memory, processes=counted)


def usage_payload(usage: dict[str, dict[str, Reading]]) -> list[dict[str, object]]:
    """The readings as sent to the pages: per agent, its conversations and their sum."""
    agents: list[dict[str, object]] = []
    for agent_id, chats in sorted(usage.items()):
        conversations = [
            {"chat": chat_id, "cpu_percent": r.cpu_percent, "memory_bytes": r.memory_bytes}
            for chat_id, r in sorted(chats.items())
        ]
        agents.append(
            {
                "agent": agent_id,
                "cpu_percent": round(sum(r.cpu_percent for r in chats.values()), 1),
                "memory_bytes": sum(r.memory_bytes for r in chats.values()),
                "conversations": conversations,
            }
        )
    return agents
