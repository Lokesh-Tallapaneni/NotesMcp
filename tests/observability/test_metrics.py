"""Tests for the in-process metrics registry (N-obs)."""

from __future__ import annotations

from notesmcp.observability import metrics
from notesmcp.observability.metrics import _Registry


def test_counter_and_labels() -> None:
    reg = _Registry()
    reg.register_counter("c_total", "help")
    reg.inc("c_total", {"a": "1"})
    reg.inc("c_total", {"a": "1"})
    reg.inc("c_total", {"a": "2"})
    out = reg.render()
    assert 'c_total{a="1"} 2' in out
    assert 'c_total{a="2"} 1' in out
    assert "# TYPE c_total counter" in out


def test_histogram_buckets_are_cumulative() -> None:
    reg = _Registry()
    reg.register_histogram("h_ms", "help")
    for v in (3.0, 8.0, 40.0):
        reg.observe("h_ms", v, {"op": "x"})
    out = reg.render()
    assert 'h_ms_bucket{le="5",op="x"} 1' in out  # only 3.0
    assert 'h_ms_bucket{le="10",op="x"} 2' in out  # 3.0, 8.0
    assert 'h_ms_bucket{le="50",op="x"} 3' in out  # all three
    assert 'h_ms_bucket{le="+Inf",op="x"} 3' in out
    assert 'h_ms_count{op="x"} 3' in out
    assert 'h_ms_sum{op="x"} 51' in out


def test_label_escaping() -> None:
    reg = _Registry()
    reg.register_counter("e_total", "help")
    reg.inc("e_total", {"k": 'a"b'})
    assert 'k="a\\"b"' in reg.render()


def test_module_metrics_emit_after_traffic() -> None:
    # Prometheus convention: a metric with no samples emits no lines. Once a
    # sample lands, the series (and its HELP/TYPE) appears.
    metrics.registry.inc(metrics.HTTP_REQUESTS, {"method": "GET", "status": "2xx"})
    metrics.registry.inc(metrics.MCP_TOOL_CALLS, {"tool": "search", "outcome": "ok"})
    out = metrics.render()
    assert metrics.HTTP_REQUESTS in out
    assert metrics.MCP_TOOL_CALLS in out
