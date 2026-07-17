"""In-memory metrics aggregation over observability events.

A HookRegistry sink that turns the existing event stream into counters the
gateway can expose at GET /metrics — no external vendor required. Counters
reset on process restart; export to Prometheus/Langfuse by registering an
additional hook, not by changing emitters.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Any

from legal_ai_platform.observability.events import ObservabilityEvent


class _LatencyAgg:
    """Count / total / max aggregation for one operation's latency."""

    __slots__ = ("count", "total_ms", "max_ms")

    def __init__(self) -> None:
        self.count = 0
        self.total_ms = 0.0
        self.max_ms = 0.0

    def record(self, latency_ms: float) -> None:
        self.count += 1
        self.total_ms += latency_ms
        if latency_ms > self.max_ms:
            self.max_ms = latency_ms

    def snapshot(self) -> dict[str, float | int]:
        avg = self.total_ms / self.count if self.count else 0.0
        return {"count": self.count, "avg_ms": round(avg, 1), "max_ms": round(self.max_ms, 1)}


class MetricsHook:
    """Aggregates observability events into counters for GET /metrics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._event_counts: dict[str, int] = defaultdict(int)
        self._query_status_counts: dict[str, int] = defaultdict(int)
        self._failure_counts: dict[str, int] = defaultdict(int)
        self._tool_calls: dict[str, _LatencyAgg] = defaultdict(_LatencyAgg)
        self._tool_failures: dict[str, int] = defaultdict(int)
        self._operation_latency: dict[str, _LatencyAgg] = defaultdict(_LatencyAgg)
        self._research_mode_counts: dict[str, int] = defaultdict(int)

    def handle(self, event: ObservabilityEvent) -> None:
        with self._lock:
            self._event_counts[event.event_type] += 1

            if event.event_type == "query_completed":
                status = getattr(event, "status", "") or "unknown"
                self._query_status_counts[status] += 1
                self._operation_latency["query_total"].record(
                    float(getattr(event, "total_time_ms", 0) or 0)
                )
            elif event.event_type == "failure":
                operation = getattr(event, "operation", "") or "unknown"
                self._failure_counts[operation] += 1
            elif event.event_type == "tool_called":
                tool = getattr(event, "tool_name", "") or "unknown"
                self._tool_calls[tool].record(float(getattr(event, "latency_ms", 0.0) or 0.0))
                if not getattr(event, "success", True):
                    self._tool_failures[tool] += 1
            elif event.event_type == "latency":
                operation = getattr(event, "operation", "") or "unknown"
                self._operation_latency[operation].record(
                    float(getattr(event, "latency_ms", 0.0) or 0.0)
                )
            elif event.event_type == "research_completed":
                mode = getattr(event, "mode", "") or "unknown"
                self._research_mode_counts[mode] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "uptime_seconds": round(time.time() - self._started_at, 1),
                "events": dict(self._event_counts),
                "queries_by_status": dict(self._query_status_counts),
                "failures_by_operation": dict(self._failure_counts),
                "tool_calls": {name: agg.snapshot() for name, agg in self._tool_calls.items()},
                "tool_failures": dict(self._tool_failures),
                "latency_by_operation": {
                    name: agg.snapshot() for name, agg in self._operation_latency.items()
                },
                "research_by_mode": dict(self._research_mode_counts),
            }
