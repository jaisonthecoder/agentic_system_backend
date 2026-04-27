"""
layer5_observability/tracer.py

Production-grade LLM observability — powered by Langfuse (Phase 2 upgrade).

Langfuse replaces the placeholder in-memory tracer with a real trace store that:
  - Records every LLM call with token counts, cost, model, latency
  - Records every tool/skill invocation as a nested span
  - Links user feedback scores (1-5 stars) to exact traces
  - Self-hosted OR cloud: set LANGFUSE_HOST=http://localhost:3000 for local Docker
  - Provides a dashboard at http://localhost:3000 (self-hosted)

Backward-compatible API: base_agent.py uses tracer.start_trace() / tracer.span()
— zero changes needed there.

Self-hosted Langfuse (add to docker-compose.yml):
  services:
    langfuse:
      image: langfuse/langfuse:2
      ports: ["3000:3000"]
      environment:
        DATABASE_URL: postgresql://user:pass@postgres:5432/langfuse
        NEXTAUTH_SECRET: changeme
        NEXTAUTH_URL: http://localhost:3000

Config (.env):
  LANGFUSE_PUBLIC_KEY=pk-lf-...
  LANGFUSE_SECRET_KEY=sk-lf-...
  LANGFUSE_HOST=http://localhost:3000   # omit for cloud.langfuse.com
"""
from __future__ import annotations
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


# ─────────────────────────────────────────────────────────────────────────────
# Langfuse client — lazy init, graceful fallback if not configured
# ─────────────────────────────────────────────────────────────────────────────

def _get_langfuse_client():
    """
    Returns a Langfuse client if configured, else None.
    Gracefully degrades: if Langfuse is not installed or no keys set,
    the tracer silently falls back to in-memory spans (original behaviour).
    """
    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        return None
    try:
        from langfuse import Langfuse
        return Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            host=settings.langfuse_host,
        )
    except ImportError:
        return None
    except Exception as e:
        print(f"  [Langfuse] Init failed ({e}) — using in-memory tracer")
        return None


_langfuse: Any = None   # lazy-loaded singleton


def _lf():
    """Lazy Langfuse singleton."""
    global _langfuse
    if _langfuse is None:
        _langfuse = _get_langfuse_client()
    return _langfuse


# ─────────────────────────────────────────────────────────────────────────────
# Span — same dataclass as original (used by in-memory fallback)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Span:
    name: str
    trace_id: str
    span_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    parent_id: str | None = None
    start_time: float = field(default_factory=time.time)
    end_time: float | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    status: str = "OK"
    _lf_span: Any = field(default=None, repr=False)   # Langfuse span object

    @property
    def duration_ms(self) -> float:
        if self.end_time:
            return (self.end_time - self.start_time) * 1000
        return 0.0

    def end(self, status: str = "OK"):
        self.end_time = time.time()
        self.status = status
        if self._lf_span:
            try:
                self._lf_span.end(
                    level="ERROR" if status == "ERROR" else "DEFAULT",
                )
            except Exception:
                pass

    def set_attribute(self, key: str, value: Any):
        self.attributes[key] = value
        if self._lf_span:
            try:
                self._lf_span.update(metadata={key: value})
            except Exception:
                pass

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


# ─────────────────────────────────────────────────────────────────────────────
# Tracer — same interface as original + Langfuse backend
# ─────────────────────────────────────────────────────────────────────────────

class Tracer:
    """
    Drop-in replacement for the old in-memory Tracer.
    Same API: start_trace(), span(), get_trace(), print_trace()

    When Langfuse is configured:
      - start_trace()  → creates a Langfuse Trace
      - span()         → creates a Langfuse Span (nested under the trace)
      - Spans include: input tokens, output tokens, cost, model, latency
      - record_user_feedback() → links a 1-5 star rating to the exact trace

    When Langfuse is NOT configured (no keys set):
      - Falls back to original in-memory behaviour, zero errors
    """

    def __init__(self):
        self._traces: dict[str, list[Span]] = {}          # in-memory fallback store
        self._lf_traces: dict[str, Any] = {}              # langfuse trace objects

    def start_trace(self, name: str, user_id: str = "system", metadata: dict | None = None) -> str:
        """Create a new trace. Returns trace_id used for all subsequent spans."""
        trace_id = uuid.uuid4().hex
        self._traces[trace_id] = []

        lf = _lf()
        if lf:
            try:
                lf_trace = lf.trace(
                    id=trace_id,
                    name=name,
                    user_id=user_id,
                    metadata=metadata or {},
                )
                self._lf_traces[trace_id] = lf_trace
            except Exception as e:
                print(f"  [Langfuse] trace creation failed: {e}")

        return trace_id

    @contextmanager
    def span(self, trace_id: str, name: str, parent_id: str | None = None, **attrs):
        """
        Context manager that creates a span nested under the given trace.
        Automatically ends the span and records duration on exit.
        """
        lf_span_obj = None
        lf_trace = self._lf_traces.get(trace_id)
        if lf_trace:
            try:
                lf_span_obj = lf_trace.span(
                    name=name,
                    metadata=attrs or {},
                    start_time=__import__("datetime").datetime.utcnow(),
                )
            except Exception:
                pass

        s = Span(
            name=name,
            trace_id=trace_id,
            parent_id=parent_id,
            attributes=attrs,
            _lf_span=lf_span_obj,
        )
        self._traces.setdefault(trace_id, []).append(s)

        try:
            yield s
            s.end("OK")
        except Exception as exc:
            s.set_attribute("error", str(exc))
            s.end("ERROR")
            raise

    def record_llm_call(
        self,
        trace_id: str,
        name: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost_usd: float,
        input_messages: list | None = None,
        output_content: str = "",
    ):
        """
        Record a structured LLM generation span in Langfuse.
        Called by base_agent._agentic_loop() after each LLM response.
        Provides token counts and cost in the Langfuse dashboard.
        """
        lf_trace = self._lf_traces.get(trace_id)
        if lf_trace:
            try:
                lf_trace.generation(
                    name=name,
                    model=model,
                    usage={
                        "input": input_tokens,
                        "output": output_tokens,
                        "total": input_tokens + output_tokens,
                        "unit": "TOKENS",
                    },
                    input=input_messages or [],
                    output=output_content,
                    metadata={"cost_usd": round(cost_usd, 6)},
                )
            except Exception as e:
                print(f"  [Langfuse] generation record failed: {e}")

    def record_user_feedback(
        self,
        trace_id: str,
        score: float,
        comment: str = "",
        user_id: str = "user",
    ):
        """
        Link a user feedback score (0.0–1.0) to a trace.
        Called from POST /api/v1/feedback endpoint.
        Score appears in Langfuse's Scores dashboard linked to the exact trace.
        """
        lf = _lf()
        if lf:
            try:
                lf.score(
                    trace_id=trace_id,
                    name="user_feedback",
                    value=score,       # 0.0–1.0 (normalized from 1-5 stars)
                    comment=comment,
                    data_type="NUMERIC",
                )
            except Exception as e:
                print(f"  [Langfuse] score record failed: {e}")

    def flush(self):
        """Flush pending Langfuse events — call at shutdown."""
        lf = _lf()
        if lf:
            try:
                lf.flush()
            except Exception:
                pass

    def get_trace(self, trace_id: str) -> list[dict]:
        return [s.to_dict() for s in self._traces.get(trace_id, [])]

    def print_trace(self, trace_id: str):
        spans = self._traces.get(trace_id, [])
        lf = _lf()
        lf_url = ""
        if lf and trace_id in self._lf_traces:
            host = settings.langfuse_host.rstrip("/")
            lf_url = f"  🔗 {host}/trace/{trace_id}"
        print(f"\n  📊 Trace [{trace_id[:8]}…]{lf_url}")
        for s in spans:
            indent = "  │  " if s.parent_id else "  ├─ "
            status_icon = "✓" if s.status == "OK" else "✗"
            print(f"  {indent}{status_icon} {s.name:40s} {s.duration_ms:7.1f} ms")


tracer = Tracer()


# ─────────────────────────────────────────────────────────────────────────────
# RunMetrics — unchanged from original (base_agent.py depends on this)
# ─────────────────────────────────────────────────────────────────────────────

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



# ─────────────────────────────────────────────────────────────────────────────
# RunMetrics — unchanged from original (base_agent.py depends on this)