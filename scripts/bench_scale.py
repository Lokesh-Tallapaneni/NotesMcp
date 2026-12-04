"""Latency and size of the API calls the web pages make, against a running server.

Pair with ``scripts/seed_scale.py``: seed a throwaway database, start ``notesmcp --web`` on it, then

    uv run python scripts/bench_scale.py --base http://127.0.0.1:8782 --db /tmp/perf/notes.db

For each endpoint: the first (cold) call, then ``--runs`` sequential calls (p50/p95/p99) and the same
number spread over ``--concurrency`` parallel clients. ``--db`` is read (read-only) only to pick
sample ids: an item with attachments, a project, a search word. Prints one JSON line per endpoint
and a table at the end.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import statistics
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx


@dataclass(slots=True)
class Call:
    name: str
    method: str
    path: str
    body: dict[str, object] | None = None


@dataclass(slots=True)
class Result:
    name: str
    status: int = 0
    size_kb: float = 0.0
    cold_ms: float = 0.0
    seq: list[float] = field(default_factory=list)
    par: list[float] = field(default_factory=list)


def _sample_ids(db: Path) -> dict[str, str]:
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        item = conn.execute(
            "SELECT item_id FROM attachments GROUP BY item_id ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
        task = conn.execute(
            "SELECT blocked_id FROM dependencies d JOIN items i ON i.id = d.blocked_id "
            "WHERE i.archived = 0 GROUP BY blocked_id ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
        project = conn.execute(
            "SELECT project_id FROM items WHERE project_id IS NOT NULL GROUP BY project_id "
            "ORDER BY COUNT(*) DESC LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()
    return {"item": item, "task": task, "project": project}


def _calls(ids: dict[str, str]) -> list[Call]:
    item, task, project = ids["item"], ids["task"], ids["project"]
    return [
        Call("today view", "GET", "/api/v1/today/view"),
        Call("tasks view", "GET", "/api/v1/tasks/view"),
        Call("tasks view +done", "GET", "/api/v1/tasks/view?include_done=true"),
        Call("nav counts", "GET", "/api/v1/nav/counts"),
        Call("nav about", "GET", "/api/v1/nav/about"),
        Call(
            "notes list",
            "GET",
            "/api/v1/queries/find-items?is_task=false&order_by=updated&limit=200",
        ),
        Call(
            "upcoming due",
            "GET",
            "/api/v1/queries/find-items?is_task=true&done=false&has_due=true&order_by=due&order=asc&limit=200",
        ),
        Call(
            "upcoming no due",
            "GET",
            "/api/v1/queries/find-items?is_task=true&done=false&has_due=false&limit=500&compact=true",
        ),
        Call(
            "search FTS",
            "POST",
            "/api/v1/queries/search?text=retry%20token&limit=50&remote=off",
            {},
        ),
        Call("search prefix", "POST", "/api/v1/queries/search?text=PLAT&limit=50&remote=off", {}),
        Call("palette", "GET", "/api/v1/palette?q=refresh"),
        Call("inbox changes", "GET", "/api/v1/inbox/changes"),
        Call("activity feed", "GET", "/api/v1/activity/feed?limit=50&offset=0"),
        Call("activity 200", "GET", "/api/v1/activity/feed?limit=200"),
        Call(
            "projects list",
            "POST",
            "/api/v1/projects/list",
            {"include_archived": False, "limit": 500},
        ),
        Call("project view", "GET", f"/api/v1/projects/{project}/view"),
        Call("graph", "GET", "/api/v1/graph"),
        Call("stats 28d", "GET", "/api/v1/queries/stats?days=28"),
        Call(
            "summarize src/status",
            "POST",
            "/api/v1/queries/summarize",
            {"group_by": ["source", "status"], "is_task": True},
        ),
        Call(
            "summarize tag/status",
            "POST",
            "/api/v1/queries/summarize",
            {"group_by": ["tag", "status"], "is_task": True},
        ),
        Call("tags list", "POST", "/api/v1/tags/list", {"offset": 0}),
        Call("item view", "GET", f"/api/v1/items/{item}/view"),
        Call("task view (blocked)", "GET", f"/api/v1/items/{task}/view"),
        Call("item history", "GET", f"/api/v1/items/{item}/history?limit=20"),
        Call("item comments", "GET", f"/api/v1/items/{item}/comments"),
        Call("attachments list", "GET", f"/api/v1/items/{item}/attachments"),
        Call("task statuses", "GET", f"/api/v1/tasks/statuses?ids={task},{item}"),
        Call("pins", "GET", "/api/v1/queries/find-items?pinned=true"),
        Call("saved views", "GET", "/api/v1/saved-views"),
        Call("export", "GET", "/api/v1/export"),
    ]


RATE_LIMITED: list[int] = [0]


async def _one(client: httpx.AsyncClient, call: Call) -> tuple[float, int, int]:
    """One timed call; a 429 is counted, waited out and retried, never timed."""
    while True:
        started = time.perf_counter()
        if call.method == "GET":
            response = await client.get(call.path)
        else:
            response = await client.post(call.path, json=call.body)
        elapsed = (time.perf_counter() - started) * 1000
        if response.status_code != 429:
            return elapsed, response.status_code, len(response.content)
        RATE_LIMITED[0] += 1
        await asyncio.sleep(float(response.headers.get("x-ratelimit-reset", "5")))


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


async def bench(base: str, calls: list[Call], runs: int, concurrency: int) -> list[Result]:
    results: list[Result] = []
    async with httpx.AsyncClient(base_url=base, timeout=120) as client:
        for call in calls:
            result = Result(call.name)
            result.cold_ms, result.status, size = await _one(client, call)
            result.size_kb = round(size / 1024, 1)
            runs_here = max(2, runs // 5) if call.name == "export" else runs
            for _ in range(runs_here):
                result.seq.append((await _one(client, call))[0])
            queue = list(range(runs_here))

            async def worker(
                call: Call = call, result: Result = result, queue: list[int] = queue
            ) -> None:
                while queue:
                    queue.pop()
                    result.par.append((await _one(client, call))[0])

            await asyncio.gather(*(worker() for _ in range(concurrency)))
            results.append(result)
            print(json.dumps(_row(result)), flush=True)
    return results


def _row(r: Result) -> dict[str, object]:
    return {
        "name": r.name,
        "status": r.status,
        "kb": r.size_kb,
        "cold": round(r.cold_ms),
        "p50": round(statistics.median(r.seq)),
        "p95": round(_pct(r.seq, 0.95)),
        "p99": round(_pct(r.seq, 0.99)),
        "c10_p50": round(statistics.median(r.par)),
        "c10_p95": round(_pct(r.par, 0.95)),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="http://127.0.0.1:8782")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=20)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--only", default="", help="comma-separated endpoint names")
    args = parser.parse_args()
    calls = _calls(_sample_ids(args.db))
    if args.only:
        wanted = {n.strip() for n in args.only.split(",")}
        calls = [c for c in calls if c.name in wanted]
    results = asyncio.run(bench(args.base, calls, args.runs, args.concurrency))
    print(
        f"\n| endpoint | status | KB | cold | p50 | p95 | p99 | c{args.concurrency} p50 | c{args.concurrency} p95 |"
    )
    print("|---|---|---|---|---|---|---|---|---|")
    for r in results:
        row = _row(r)
        print("| " + " | ".join(str(v) for v in row.values()) + " |")
    print(f"\nrate-limited (429) responses waited out: {RATE_LIMITED[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
