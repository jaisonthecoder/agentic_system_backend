"""
layer5_observability/tracer.py

OpenTelemetry-compatible tracing for every agent run.
Emits spans for LLM calls, tool invocations, and hook execution.
Compatible with LangFuse, Jaeger, and Datadog.
"""
from __future__ import annotations
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    parent_id: str | None = None
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "OK"          # OK | ERROR

    @property
    def duration_ms(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time) * 1000
        return 0.0

    def end(self, status: str = "OK"):
        self.end_time = time.time()
        self.status = status

    def set_attribute(self, key: str, value: Any):
        self.attributes[key] = value

    def to_dict(self) -> dict:
        return {
            "trace_id": self.trace_id,
            "span_id": self.span_id,
            "parent_id": self.parent_id,
            "name": self.name,
            "duration_ms": round(self.duration_ms, 2),
            "status": self.status,
            "attributes": self.attributes,
        }


class Tracer:
    """
    Lightweight tracer that collects spans and can export them.
    In production, replace with opentelemetry.trace SDK.
    """

    def __init__(self):
        self._traces: dict[str, list[Span]] = {}

    def start_trace(self, name: str) -> str:
        trace_id = uuid.uuid4().hex
        self._traces[trace_id] = []
        return trace_id

    @contextmanager
    def span(self, trace_id: str, name: str, parent_id: str | None = None, **attrs):
        s = Span(name=name, trace_id=trace_id, parent_id=parent_id, attributes=attrs)
        self._traces.setdefault(trace_id, []).append(s)
        try:
            yield s
            s.end("OK")
        except Exception as exc:
            s.set_attribute("error", str(exc))
            s.end("ERROR")
            raise

    def get_trace(self, trace_id: str) -> list[dict]:
        return [s.to_dict() for s in self._traces.get(trace_id, [])]

    def print_trace(self, trace_id: str):
        spans = self._traces.get(trace_id, [])
        print(f"\n  📊 Trace [{trace_id[:8]}…]")
        for s in spans:
            indent = "  │  " if s.parent_id else "  ├─ "
            status_icon = "✓" if s.status == "OK" else "✗"
            print(f"  {indent}{status_icon} {s.name:40s} {s.duration_ms:7.1f} ms")


tracer = Tracer()


# ── Metrics collector ──────────────────────────────────────────────────────────

@dataclass
class RunMetrics:
    run_id: str
    agent_type: str
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    tool_calls: int = 0
    llm_calls: int = 0
    cost_usd: float = 0.0
    success: bool = False
    error: str | None = None

    @property
    def latency_ms(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time) * 1000
        return 0.0

    def finish(self, success: bool = True, error: str | None = None):
        self.end_time = time.time()
        self.success = success
        self.error = error

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "agent_type": self.agent_type,
            "latency_ms": round(self.latency_ms, 1),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "cost_usd": round(self.cost_usd, 6),
            "tool_calls": self.tool_calls,
            "llm_calls": self.llm_calls,
            "success": self.success,
            "error": self.error,
        }


class MetricsCollector:
    def __init__(self):
        self._runs: list[RunMetrics] = []

    def new_run(self, agent_type: str) -> RunMetrics:
        m = RunMetrics(run_id=uuid.uuid4().hex[:8], agent_type=agent_type)
        self._runs.append(m)
        return m

    def summary(self) -> dict:
        if not self._runs:
            return {}
        finished = [r for r in self._runs if r.end_time]
        return {
            "total_runs": len(self._runs),
            "success_rate": sum(1 for r in finished if r.success) / max(len(finished), 1),
            "avg_latency_ms": sum(r.latency_ms for r in finished) / max(len(finished), 1),
            "total_cost_usd": sum(r.cost_usd for r in self._runs),
            "total_tokens": sum(r.input_tokens + r.output_tokens for r in self._runs),
        }


metrics_collector = MetricsCollector()
