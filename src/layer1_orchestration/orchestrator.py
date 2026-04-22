"""
layer1_orchestration/orchestrator.py

The Orchestration Brain — decomposes goals into plans, routes tasks to
the right agent archetype, manages fan-out/join, and runs the feedback loop.
"""
from __future__ import annotations
import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
from src.layer2_agents.base_agent import (
    AutonomousAgent, AssistantAgent, PipelineAgent,
    EventDrivenAgent, PipelineStep, EventTrigger,
)
from src.layer3_skills.registry import skill_registry


# ─────────────────────────────────────────────────────────────────────────────
# Planner — goal decomposition via chain-of-thought
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TaskPlan:
    goal: str
    steps: list[dict]       # [{id, description, agent_type, dependencies}]
    agent_type: str         # top-level routing decision
    parallel_groups: list[list[str]] = field(default_factory=list)


class Planner:
    """
    Converts a high-level goal string into a structured TaskPlan.
    Uses the LLM with chain-of-thought to do goal decomposition.
    """
    SYSTEM_PROMPT = """You are a task planning AI. Given a goal, decompose it into ordered steps.
For each step, decide which agent type to use:
- autonomous: long-running, unattended work (code gen, file ops, analysis)
- assistant:  interactive Q&A or explanation
- pipeline:   deterministic multi-step workflow
- event:      reactive to system events

Respond ONLY as valid JSON:
{
  "agent_type": "autonomous|assistant|pipeline|event",
  "steps": [
    {"id": "step1", "description": "...", "agent_type": "...", "dependencies": []}
  ]
}"""

    def __init__(self):
        self.llm = get_llm_provider()

    async def plan(self, goal: str) -> TaskPlan:
        print(f"\n  🧠 Planner: decomposing goal…")
        messages = [LLMMessage(role="user", content=f"Goal: {goal}")]
        response = await self.llm.complete(messages=messages, system=self.SYSTEM_PROMPT)

        try:
            import json, re
            # Extract JSON from response
            raw = response.content.strip()
            match = re.search(r'\{.*\}', raw, re.DOTALL)
            if match:
                data = json.loads(match.group())
            else:
                raise ValueError("No JSON in planner response")
        except Exception:
            # Fallback: simple single-step plan
            data = {
                "agent_type": "autonomous",
                "steps": [{"id": "step1", "description": goal, "agent_type": "autonomous", "dependencies": []}]
            }

        plan = TaskPlan(
            goal=goal,
            steps=data.get("steps", []),
            agent_type=data.get("agent_type", "autonomous"),
        )
        print(f"  🧠 Planner: {len(plan.steps)} steps → agent_type={plan.agent_type}")
        for s in plan.steps:
            deps = f" (after: {s.get('dependencies')})" if s.get("dependencies") else ""
            print(f"       • [{s['id']}] {s['description'][:60]}{deps}")
        return plan


# ─────────────────────────────────────────────────────────────────────────────
# Task Router — maps plan → agent instance
# ─────────────────────────────────────────────────────────────────────────────

class TaskRouter:
    """Maps a TaskPlan to the correct agent archetype."""

    def route(self, plan: TaskPlan, agent_id: str = None) -> Any:
        agent_id = agent_id or f"agent-{plan.agent_type}"
        agent_map = {
            "autonomous": lambda: AutonomousAgent(agent_id=agent_id),
            "assistant":  lambda: AssistantAgent(agent_id=agent_id),
            "pipeline":   lambda: self._build_pipeline(plan, agent_id),
            "event":      lambda: EventDrivenAgent(
                agent_id=agent_id,
                triggers=[EventTrigger("generic")],
                handler_prompt="Handle incoming events and take appropriate action."
            ),
        }
        factory = agent_map.get(plan.agent_type, agent_map["autonomous"])
        agent = factory()
        print(f"  🔀 Router: dispatching to {type(agent).__name__} (id={agent_id})")
        return agent

    @staticmethod
    def _build_pipeline(plan: TaskPlan, agent_id: str) -> PipelineAgent:
        steps = [
            PipelineStep(
                name=s["id"],
                skill_name=s.get("skill", "summarise_text"),
                arguments_template=s.get("args", {"text": "{input.task}"}),
                depends_on=s.get("dependencies", []),
            )
            for s in plan.steps
        ]
        return PipelineAgent(agent_id=agent_id, steps=steps)


# ─────────────────────────────────────────────────────────────────────────────
# Context Manager — shared memory & state
# ─────────────────────────────────────────────────────────────────────────────

class ContextManager:
    """
    Maintains conversation history, execution state, and shared variables
    across the entire multi-agent lifecycle.
    Persisted to Redis (hot) and Postgres (cold) in production.
    """

    def __init__(self):
        self._sessions: dict[str, dict] = {}

    def get_or_create(self, session_id: str) -> dict:
        if session_id not in self._sessions:
            self._sessions[session_id] = {
                "session_id": session_id,
                "history": [],
                "variables": {},
                "run_ids": [],
            }
        return self._sessions[session_id]

    def append_history(self, session_id: str, role: str, content: str):
        session = self.get_or_create(session_id)
        session["history"].append({"role": role, "content": content})

    def set_variable(self, session_id: str, key: str, value: Any):
        self.get_or_create(session_id)["variables"][key] = value

    def get_variable(self, session_id: str, key: str) -> Any:
        return self.get_or_create(session_id)["variables"].get(key)


context_manager = ContextManager()


# ─────────────────────────────────────────────────────────────────────────────
# Feedback Loop — reflection and eval scoring
# ─────────────────────────────────────────────────────────────────────────────

class FeedbackLoop:
    """
    Evaluates agent output quality.
    If score is below threshold, retries with improved prompt.
    """

    def __init__(self, min_score: float = 0.7, max_retries: int = 2):
        self.min_score = min_score
        self.max_retries = max_retries
        self.llm = get_llm_provider()

    async def evaluate(self, goal: str, output: str) -> float:
        """Score 0.0–1.0: does the output satisfy the goal?"""
        prompt = (
            f"Goal: {goal}\n\nOutput:\n{output}\n\n"
            "Score this output from 0.0 to 1.0 (1=perfect). "
            "Respond with ONLY a number like 0.85"
        )
        response = await self.llm.complete(
            messages=[LLMMessage(role="user", content=prompt)],
            max_tokens=10,
        )
        try:
            score = float(response.content.strip())
            return min(max(score, 0.0), 1.0)
        except ValueError:
            return 0.8  # default if parsing fails

    async def run_with_retry(self, agent, ctx_input: dict, goal: str, user_id: str) -> tuple[Any, float]:
        for attempt in range(self.max_retries + 1):
            result = await agent.run(ctx_input, user_id=user_id)
            score = await self.evaluate(goal, str(result))
            print(f"  🔁 Feedback Loop: attempt {attempt+1}/{self.max_retries+1}, score={score:.2f}")
            if score >= self.min_score:
                return result, score
            # Augment input for retry
            ctx_input = {**ctx_input, "task": ctx_input.get("task", "") +
                         f"\n\n[RETRY {attempt+1}] Previous attempt scored {score:.2f}. Please improve."}
        return result, score


# ─────────────────────────────────────────────────────────────────────────────
# Orchestrator — the master engine
# ─────────────────────────────────────────────────────────────────────────────

class Orchestrator:
    """
    The top-level brain. Receives a goal, plans, routes, executes,
    and optionally runs the feedback loop for quality assurance.
    Handles fan-out (concurrent subtasks) and join (result synthesis).
    """

    def __init__(self):
        self.planner = Planner()
        self.router = TaskRouter()
        self.feedback_loop = FeedbackLoop()

    async def run(
        self,
        goal: str,
        user_id: str = "system",
        user_roles: list[str] = None,
        session_id: str = None,
        use_feedback_loop: bool = False,
    ) -> dict:
        session_id = session_id or uuid.uuid4().hex[:8]
        print(f"\n{'='*60}")
        print(f"  🎯 Orchestrator starting | session={session_id}")
        print(f"  Goal: {goal}")
        print(f"{'='*60}")

        # 1. Plan
        plan = await self.planner.plan(goal)

        # 2. Route
        agent = self.router.route(plan, agent_id=f"{plan.agent_type}-{session_id}")

        # 3. Execute (with optional feedback loop)
        input_data = {"task": goal, "goal": goal, "session_id": session_id}

        if use_feedback_loop:
            result, score = await self.feedback_loop.run_with_retry(
                agent, input_data, goal, user_id
            )
        else:
            result = await agent.run(input_data, user_id=user_id, user_roles=user_roles)
            score = None

        # 4. Store in context
        context_manager.append_history(session_id, "user", goal)
        context_manager.append_history(session_id, "assistant", str(result))

        return {
            "session_id": session_id,
            "goal": goal,
            "agent_type": plan.agent_type,
            "steps": len(plan.steps),
            "result": result,
            "eval_score": score,
        }

    async def fan_out(self, goals: list[str], user_id: str = "system") -> list[dict]:
        """Execute multiple goals concurrently (fan-out pattern)."""
        print(f"\n  🌐 Fan-out: running {len(goals)} goals concurrently…")
        tasks = [self.run(goal, user_id=user_id) for goal in goals]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [r if not isinstance(r, Exception) else {"error": str(r)} for r in results]
