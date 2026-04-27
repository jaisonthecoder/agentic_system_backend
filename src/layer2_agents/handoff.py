"""
layer2_agents/handoff.py

Agent-to-Agent (A2A) communication bus (Phase 6).

Allows any agent to delegate a sub-task to another specialist agent
mid-execution, without going back through the orchestrator.

Usage in any agent:
    from src.layer2_agents.handoff import agent_bus
    result = await agent_bus.delegate(
        from_agent="code_reviewer",
        to_agent="security_scanner",
        task="Check this diff for SQL injection: ...",
        payload={"diff": "..."},
        session_id=ctx.run_id,
    )

The A2A map (which agents can call which) is defined in ALLOWED_HANDOFFS below.
Attempting an unlisted handoff raises PermissionError — enforces governance.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any
import asyncio
import uuid
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─────────────────────────────────────────────────────────────────────────────
# A2A Governance Map — which agents are allowed to delegate to which
# Add new entries here as new specialists are added to the platform
# ─────────────────────────────────────────────────────────────────────────────

ALLOWED_HANDOFFS: dict[str, list[str]] = {
    # Any agent may delegate to any of these generic workers
    "*": ["executor", "summariser", "formatter"],

    # Specific specialist permissions
    "orchestrator":      ["*"],           # orchestrator can delegate to anyone
    "code_reviewer":     ["security_scanner", "test_runner", "linter"],
    "security_scanner":  ["dependency_checker"],
    "project_manager":   ["code_reviewer", "test_runner", "deployment"],
    "data_analyst":      ["summariser", "formatter"],
    "devops_engineer":   ["test_runner", "deployment"],
    "fullstack_dev":     ["code_reviewer", "test_runner", "linter"],
}


# ─────────────────────────────────────────────────────────────────────────────
# A2A Message types
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class AgentHandoff:
    """A request from one agent to delegate work to another."""
    from_agent: str
    to_agent: str
    task: str
    payload: dict = field(default_factory=dict)
    handoff_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    session_id: str = ""


@dataclass
class AgentResult:
    """The result of a delegated task."""
    handoff_id: str
    from_agent: str
    to_agent: str
    result: str
    success: bool
    error: str | None = None
    latency_ms: float = 0.0


# ─────────────────────────────────────────────────────────────────────────────
# Agent Message Bus
# ─────────────────────────────────────────────────────────────────────────────

class AgentMessageBus:
    """
    In-process message bus for A2A delegation.

    In a distributed deployment, replace with a proper message queue
    (Redis pub/sub, NATS, or RabbitMQ).
    """

    def __init__(self):
        self._registry: dict[str, Any] = {}          # agent_id → agent instance
        self._history: list[AgentHandoff] = []        # audit trail

    def register(self, agent_id: str, agent: Any):
        """Register an agent instance so the bus can route to it."""
        self._registry[agent_id] = agent

    def _check_permission(self, from_agent: str, to_agent: str):
        """Enforce the A2A governance map."""
        allowed = ALLOWED_HANDOFFS.get(from_agent, []) + ALLOWED_HANDOFFS.get("*", [])
        if "*" in allowed or to_agent in allowed:
            return
        raise PermissionError(
            f"A2A policy: '{from_agent}' is not allowed to delegate to '{to_agent}'. "
            f"Add '{to_agent}' to ALLOWED_HANDOFFS['{from_agent}'] to permit this."
        )

    async def delegate(
        self,
        from_agent: str,
        to_agent: str,
        task: str,
        payload: dict | None = None,
        session_id: str = "",
        event_queue: asyncio.Queue | None = None,
    ) -> AgentResult:
        """
        Delegate a task from one agent to another.

        Args:
            from_agent:   ID of the delegating agent
            to_agent:     ID of the receiving agent
            task:         Plain-English task description
            payload:      Additional data for the receiving agent
            session_id:   Session ID (for SSE stream correlation)
            event_queue:  If provided, publishes handoff events to the SSE stream

        Returns:
            AgentResult with the result string and success flag
        """
        import time
        t0 = time.time()

        self._check_permission(from_agent, to_agent)

        handoff = AgentHandoff(
            from_agent=from_agent,
            to_agent=to_agent,
            task=task,
            payload=payload or {},
            session_id=session_id,
        )
        self._history.append(handoff)

        # Emit A2A event to SSE stream so the UI shows the delegation
        if event_queue:
            await event_queue.put({
                "event": "agent_handoff",
                "data": {
                    "from": from_agent,
                    "to": to_agent,
                    "task": task[:100],
                    "handoff_id": handoff.handoff_id,
                },
            })

        print(f"  🤝 A2A: {from_agent} → {to_agent} | task: {task[:60]}")

        # Look up the target agent in the registry
        agent = self._registry.get(to_agent)
        if agent is None:
            # Try to create a generic AutonomousAgent with the to_agent as ID
            from src.layer2_agents.base_agent import AutonomousAgent
            agent = AutonomousAgent(agent_id=to_agent)

        try:
            result = await agent.run(
                input_data={"task": task, **(payload or {})},
                user_id="a2a-bus",
                event_queue=event_queue,
            )
            latency = (time.time() - t0) * 1000
            return AgentResult(
                handoff_id=handoff.handoff_id,
                from_agent=from_agent,
                to_agent=to_agent,
                result=str(result),
                success=True,
                latency_ms=latency,
            )
        except Exception as e:
            latency = (time.time() - t0) * 1000
            print(f"  ❌ A2A: {to_agent} failed — {e}")
            return AgentResult(
                handoff_id=handoff.handoff_id,
                from_agent=from_agent,
                to_agent=to_agent,
                result=f"[Handoff failed: {e}]",
                success=False,
                error=str(e),
                latency_ms=latency,
            )

    def get_history(self, session_id: str | None = None) -> list[dict]:
        """Return audit trail of all handoffs, optionally filtered by session."""
        history = self._history
        if session_id:
            history = [h for h in history if h.session_id == session_id]
        return [
            {
                "handoff_id": h.handoff_id,
                "from": h.from_agent,
                "to": h.to_agent,
                "task": h.task[:100],
                "session_id": h.session_id,
            }
            for h in history
        ]


# ─────────────────────────────────────────────────────────────────────────────
# Singleton bus
# ─────────────────────────────────────────────────────────────────────────────

agent_bus = AgentMessageBus()
