"""Minimal in-process metrics — counters and histograms, Prometheus text format.

Dependency-free by design: NotesMCP is single-process (see the deployment
notes), so a module-level registry is the correct scope — no scrape-time
aggregation across workers is needed. Exposed at ``/metrics``.

Histograms use fixed millisecond buckets suitable for request/tool latencies.
Label sets are kept small and bounded by the callers (method, status class,
tool name, outcome) so cardinality cannot blow up from user input.
"""

from __future__ import annotations

import threading
from collections import defaultdict

# Latency buckets in milliseconds (cumulative upper bounds).
_LATENCY_BUCKETS_MS: tuple[float, ...] = (
    5,
    10,
    25,
    50,
    100,
    250,
    500,
    1000,
    2500,
    5000,
)

_Labels = tuple[tuple[str, str], ...]


def _labels_key(labels: dict[str, str] | None) -> _Labels:
    if not labels:
        return ()
    return tuple(sorted(labels.items()))


class _Registry:
    """Thread-safe counters + histograms. One module-level instance."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: defaultdict[str, dict[_Labels, float]] = defaultdict(dict)
        self._hist_counts: defaultdict[str, dict[_Labels, list[int]]] = defaultdict(dict)
        self._hist_sums: defaultdict[str, dict[_Labels, float]] = defaultdict(dict)
        self._counter_help: dict[str, str] = {}
        self._hist_help: dict[str, str] = {}

    def register_counter(self, name: str, help_text: str) -> None:
        self._counter_help.setdefault(name, help_text)

    def register_histogram(self, name: str, help_text: str) -> None:
        self._hist_help.setdefault(name, help_text)

    def inc(self, name: str, labels: dict[str, str] | None = None, value: float = 1.0) -> None:
        key = _labels_key(labels)
        with self._lock:
            bucket = self._counters[name]
            bucket[key] = bucket.get(key, 0.0) + value

    def observe(self, name: str, value_ms: float, labels: dict[str, str] | None = None) -> None:
        key = _labels_key(labels)
        with self._lock:
            counts = self._hist_counts[name].setdefault(key, [0] * (len(_LATENCY_BUCKETS_MS) + 1))
            self._hist_sums[name][key] = self._hist_sums[name].get(key, 0.0) + value_ms
            placed = False
            for i, upper in enumerate(_LATENCY_BUCKETS_MS):
                if value_ms <= upper:
                    counts[i] += 1
                    placed = True
                    break
            if not placed:
                counts[-1] += 1

    def render(self) -> str:
        """Emit the current state in Prometheus text exposition format."""
        lines: list[str] = []
        with self._lock:
            for name, series in sorted(self._counters.items()):
                if name in self._counter_help:
                    lines.append(f"# HELP {name} {self._counter_help[name]}")
                lines.append(f"# TYPE {name} counter")
                for key, val in sorted(series.items()):
                    lines.append(f"{name}{_fmt_labels(key)} {_fmt_num(val)}")
            for name, hseries in sorted(self._hist_counts.items()):
                if name in self._hist_help:
                    lines.append(f"# HELP {name} {self._hist_help[name]}")
                lines.append(f"# TYPE {name} histogram")
                for key, counts in sorted(hseries.items()):
                    cumulative = 0
                    for i, upper in enumerate(_LATENCY_BUCKETS_MS):
                        cumulative += counts[i]
                        le = {"le": _fmt_num(upper)}
                        lines.append(f"{name}_bucket{_fmt_labels(_merge(key, le))} {cumulative}")
                    cumulative += counts[-1]
                    lines.append(
                        f"{name}_bucket{_fmt_labels(_merge(key, {'le': '+Inf'}))} {cumulative}"
                    )
                    lines.append(f"{name}_count{_fmt_labels(key)} {cumulative}")
                    total = self._hist_sums[name].get(key, 0.0)
                    lines.append(f"{name}_sum{_fmt_labels(key)} {_fmt_num(total)}")
        return "\n".join(lines) + "\n"


def _merge(key: _Labels, extra: dict[str, str]) -> _Labels:
    return tuple(sorted({**dict(key), **extra}.items()))


def _fmt_labels(key: _Labels) -> str:
    if not key:
        return ""
    inner = ",".join(f'{k}="{_escape(v)}"' for k, v in key)
    return "{" + inner + "}"


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _fmt_num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(value)


# Module-level singleton and the canonical metric names.
registry = _Registry()

HTTP_REQUESTS = "notesmcp_http_requests_total"
HTTP_DURATION = "notesmcp_http_request_duration_ms"
MCP_TOOL_CALLS = "notesmcp_mcp_tool_calls_total"
MCP_TOOL_DURATION = "notesmcp_mcp_tool_duration_ms"

registry.register_counter(HTTP_REQUESTS, "HTTP requests by method and status class.")
registry.register_histogram(HTTP_DURATION, "HTTP request duration in milliseconds.")
registry.register_counter(MCP_TOOL_CALLS, "MCP tool calls by tool and outcome.")
registry.register_histogram(MCP_TOOL_DURATION, "MCP tool-call duration in milliseconds.")


def render() -> str:
    return registry.render()


__all__ = [
    "HTTP_DURATION",
    "HTTP_REQUESTS",
    "MCP_TOOL_CALLS",
    "MCP_TOOL_DURATION",
    "registry",
    "render",
]
