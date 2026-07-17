"""Tests for the in-memory MetricsHook aggregation (GET /metrics)."""

from legal_ai_platform.observability.events import (
    Failure,
    Latency,
    QueryCompleted,
    QueryReceived,
    ResearchCompleted,
    ToolCalled,
)
from legal_ai_platform.observability.metrics import MetricsHook


def test_counts_events_by_type():
    hook = MetricsHook()
    hook.handle(QueryReceived(query="q1"))
    hook.handle(QueryReceived(query="q2"))
    hook.handle(Failure(operation="retrieval.search", error="boom"))

    snap = hook.snapshot()
    assert snap["events"]["query_received"] == 2
    assert snap["events"]["failure"] == 1
    assert snap["failures_by_operation"]["retrieval.search"] == 1


def test_query_completion_status_and_latency():
    hook = MetricsHook()
    hook.handle(QueryCompleted(status="success", total_time_ms=100))
    hook.handle(QueryCompleted(status="success", total_time_ms=300))
    hook.handle(QueryCompleted(status="error", total_time_ms=50))

    snap = hook.snapshot()
    assert snap["queries_by_status"] == {"success": 2, "error": 1}
    agg = snap["latency_by_operation"]["query_total"]
    assert agg["count"] == 3
    assert agg["max_ms"] == 300.0
    assert agg["avg_ms"] == 150.0


def test_tool_calls_track_failures_separately():
    hook = MetricsHook()
    hook.handle(ToolCalled(tool_name="search", latency_ms=20.0, success=True))
    hook.handle(ToolCalled(tool_name="search", latency_ms=40.0, success=False))

    snap = hook.snapshot()
    assert snap["tool_calls"]["search"]["count"] == 2
    assert snap["tool_failures"] == {"search": 1}


def test_latency_and_research_mode_aggregation():
    hook = MetricsHook()
    hook.handle(Latency(operation="research_agent.execute", latency_ms=1000.0))
    hook.handle(ResearchCompleted(mode="normal"))
    hook.handle(ResearchCompleted(mode="normal"))
    hook.handle(ResearchCompleted(mode="deep"))

    snap = hook.snapshot()
    assert snap["latency_by_operation"]["research_agent.execute"]["count"] == 1
    assert snap["research_by_mode"] == {"normal": 2, "deep": 1}
    assert snap["uptime_seconds"] >= 0


def test_snapshot_is_json_safe_and_isolated():
    hook = MetricsHook()
    hook.handle(QueryReceived(query="q"))
    snap = hook.snapshot()
    snap["events"]["query_received"] = 999  # mutating the snapshot must not affect the hook
    assert hook.snapshot()["events"]["query_received"] == 1
