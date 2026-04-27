"""
layer1_orchestration/orchestrator.py

The Orchestration Brain — decomposes goals into plans, routes tasks to
the right agent archetype, manages fan-out/join, and runs the feedback loop.
"""
from __future__ import annotations
import asyncio
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
from src.layer6_infrastructure.cache import cache
from src.layer6_infrastructure.db import db
from src.layer2_agents.base_agent import (
    AutonomousAgent, AssistantAgent, PipelineAgent,
    EventDrivenAgent, PipelineStep, EventTrigger,
)
from src.layer3_skills.registry import skill_registry


# ─────────────────────────────────────────────────────────────────────────────
# Planner — goal decomposition via chain-of-thought
# Phase 1 upgrade: uses instructor for typed output — no more regex JSON parsing
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class TaskPlan:
    goal: str
    steps: list[dict]       # [{id, description, agent_type, dependencies}]
    agent_type: str         # top-level routing decision
    parallel_groups: list[list[str]] = field(default_factory=list)
    requires_human_review: bool = False   # signals workflow_engine to pause


# Pydantic models for instructor — strict typing replaces regex JSON parsing
try:
    from pydantic import BaseModel as _PydanticBase

    class _PlanStep(_PydanticBase):
        id: str
        description: str
        agent_type: Literal["autonomous", "assistant", "pipeline", "event"]
        dependencies: list[str] = []

    class _TaskPlanSchema(_PydanticBase):
        agent_type: Literal["autonomous", "assistant", "pipeline", "event"]
        steps: list[_PlanStep]
        requires_human_review: bool = False

    _INSTRUCTOR_AVAILABLE = True
except ImportError:
    _INSTRUCTOR_AVAILABLE = False


class Planner:
    """
    Converts a high-level goal string into a structured TaskPlan.

    Phase 1: Uses instructor + LiteLLM for typed, validated output.
    Fallback: If instructor is not installed, falls back to regex JSON parsing.
    """

    SYSTEM_PROMPT = """You are a task planning AI. Given a goal, decompose it into ordered steps.
For each step, decide which agent type to use:
- autonomous: long-running, unattended work (code gen, file ops, analysis)
- assistant:  interactive Q&A or explanation
- pipeline:   deterministic multi-step workflow
- event:      reactive to system events

Also decide if human review is needed before execution (requires_human_review: true for
destructive operations like deployments, deletions, or sending external communications)."""

    def __init__(self):
        self.llm = get_llm_provider()
        self._instructor_client = None
        if _INSTRUCTOR_AVAILABLE:
            try:
                import instructor
                import litellm
                self._instructor_client = instructor.from_litellm(litellm.acompletion)
            except ImportError:
                pass

    async def plan(self, goal: str) -> TaskPlan:
        print(f"\n  🧠 Planner: decomposing goal…")

        # ── Path A: instructor typed output (preferred) ────────────────────
        if self._instructor_client is not None:
            try:
                from config.settings import settings
                import os
                # Ensure API keys are in env for litellm
                if settings.anthropic_api_key and settings.anthropic_api_key != "demo-key":
                    os.environ.setdefault("ANTHROPIC_API_KEY", settings.anthropic_api_key)
                if settings.openai_api_key:
                    os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)
                if settings.gemini_api_key:
                    os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)

                model = self.llm._build_model_string()
                result: _TaskPlanSchema = await self._instructor_client.chat.completions.create(
                    model=model,
                    response_model=_TaskPlanSchema,
                    max_retries=2,
                    messages=[
                        {"role": "system", "content": self.SYSTEM_PROMPT},
                        {"role": "user", "content": f"Goal: {goal}"},
                    ],
                )
                plan = TaskPlan(
                    goal=goal,
                    steps=[s.model_dump() for s in result.steps],
                    agent_type=result.agent_type,
                    requires_human_review=result.requires_human_review,
                )
                print(f"  🧠 Planner [instructor]: {len(plan.steps)} steps → agent_type={plan.agent_type}")
                for s in plan.steps:
                    deps = f" (after: {s.get('dependencies')})" if s.get("dependencies") else ""
                    print(f"       • [{s['id']}] {s['description'][:60]}{deps}")
                return plan
            except Exception as e:
                print(f"  🧠 Planner [instructor] failed ({e.__class__.__name__}: {e}) — falling back to regex")

        # ── Path B: Regex JSON fallback (when instructor not available) ────
        messages = [LLMMessage(role="user", content=f"Goal: {goal}\n\nRespond ONLY as valid JSON:\n{{\"agent_type\": \"autonomous|assistant|pipeline|event\", \"steps\": [{{\"id\": \"step1\", \"description\": \"...\", \"agent_type\": \"...\", \"dependencies\": []}}], \"requires_human_review\": false}}")]
        response = await self.llm.complete(messages=messages, system=self.SYSTEM_PROMPT)
        try:
            import json, re
            raw = response.content.strip()
            match = re.search(r'\{.*\}', raw, re.DOTALL)
            data = json.loads(match.group()) if match else {}
        except Exception:
            data = {}

        plan = TaskPlan(
            goal=goal,
            steps=data.get("steps", [{"id": "step1", "description": goal, "agent_type": "autonomous", "dependencies": []}]),
            agent_type=data.get("agent_type", "autonomous"),
            requires_human_review=data.get("requires_human_review", False),
        )
        print(f"  🧠 Planner [regex fallback]: {len(plan.steps)} steps → agent_type={plan.agent_type}")
        for s in plan.steps:
            deps = f" (after: {s.get('dependencies')})" if s.get("dependencies") else ""
            print(f"       • [{s['id']}] {s['description'][:60]}{deps}")
        return plan


# ─────────────────────────────────────────────────────────────────────────────
# Task Router — maps plan → agent instance
# ─────────────────────────────────────────────────────────────────────────────

class TaskRouter:
    """Maps a TaskPlan to the correct agent archetype."""

    def route(self, plan: TaskPlan, agent_id: str = None, defn=None) -> Any:
        agent_id = agent_id or f"agent-{plan.agent_type}"
        agent_map = {
            "autonomous": lambda: AutonomousAgent(agent_id=agent_id, defn=defn),
            "assistant":  lambda: AssistantAgent(agent_id=agent_id, defn=defn),
            "pipeline":   lambda: self._build_pipeline(plan, agent_id, defn),
            "event":      lambda: EventDrivenAgent(
                agent_id=agent_id,
                triggers=[EventTrigger("generic")],
                handler_prompt=(defn.system_prompt if defn else "Handle incoming events and take appropriate action."),
                defn=defn,
            ),
        }
        factory = agent_map.get(plan.agent_type, agent_map["autonomous"])
        agent = factory()
        print(f"  🔀 Router: dispatching to {type(agent).__name__} (id={agent_id})")
        return agent

    @staticmethod
    def _build_pipeline(plan: TaskPlan, agent_id: str, defn=None) -> PipelineAgent:
        # If a stored definition has pipeline_steps, use those; otherwise use planner steps
        if defn and defn.pipeline_steps:
            steps = [
                PipelineStep(
                    name=s["name"],
                    skill_name=s.get("skill", "summarise_text"),
                    arguments_template=s.get("args", {}),
                    depends_on=s.get("depends_on", []),
                )
                for s in defn.pipeline_steps
            ]
        else:
            steps = [
                PipelineStep(
                    name=s["id"],
                    skill_name=s.get("skill", "summarise_text"),
                    arguments_template=s.get("args", {"text": "{input.task}"}),
                    depends_on=s.get("dependencies", []),
                )
                for s in plan.steps
            ]
        return PipelineAgent(agent_id=agent_id, steps=steps, defn=defn)


# ─────────────────────────────────────────────────────────────────────────────
# Context Manager — shared memory & state
# ─────────────────────────────────────────────────────────────────────────────

class ContextManager:
    """
    Persistent conversation context — hot-cold dual store.

    Read path  (fastest first):
      1. In-memory  (_sessions dict  — current process only)
      2. Redis      (hot, 24 h TTL   — survives restarts, shared across workers)
      3. Postgres   (cold, forever   — full audit trail)

    Write path (write-through):
      • In-memory updated immediately
      • Redis updated immediately (async)
      • Postgres flushed asynchronously (fire-and-forget to avoid blocking agents)

    Degrades gracefully: if Redis or Postgres is unavailable,
    the system still works using whatever stores are reachable.
    """

    def __init__(self):
        self._sessions: dict[str, dict] = {}          # in-process hot cache

    def _blank(self, session_id: str) -> dict:
        return {"session_id": session_id, "history": [], "variables": {}, "run_ids": []}

    async def get_or_create(self, session_id: str) -> dict:
        """Load session — memory → Redis → Postgres → blank."""
        if session_id in self._sessions:
            return self._sessions[session_id]

        # 2. Redis
        session = await cache.get_session(session_id)
        if session:
            self._sessions[session_id] = session
            return session

        # 3. Postgres
        session = await db.get_session(session_id)
        if session:
            self._sessions[session_id] = session
            await cache.set_session(session_id, session)   # warm Redis
            return session

        # 4. Brand new
        session = self._blank(session_id)
        self._sessions[session_id] = session
        return session

    async def append_history(self, session_id: str, role: str, content: str):
        """Append a message — write-through to Redis and Postgres."""
        session = await self.get_or_create(session_id)
        session["history"].append({"role": role, "content": content})
        # Write-through
        await cache.set_session(session_id, session)
        asyncio.create_task(db.upsert_session(
            session_id, session["history"], session["variables"], session.get("run_ids", [])
        ))

    async def set_variable(self, session_id: str, key: str, value: Any):
        """Set a named variable — write-through to Redis and Postgres."""
        session = await self.get_or_create(session_id)
        session["variables"][key] = value
        await cache.set_session(session_id, session)
        asyncio.create_task(db.upsert_session(
            session_id, session["history"], session["variables"], session.get("run_ids", [])
        ))

    async def get_variable(self, session_id: str, key: str) -> Any:
        session = await self.get_or_create(session_id)
        return session["variables"].get(key)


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
        event_queue: asyncio.Queue | None = None,
        agent_id: str | None = None,   # if set, skip Planner and use this stored agent
    ) -> dict:
        session_id = session_id or uuid.uuid4().hex[:8]
        print(f"\n{'='*60}")
        print(f"  🎯 Orchestrator starting | session={session_id}")
        print(f"  Goal: {goal}")
        if agent_id:
            print(f"  Agent: {agent_id} (specific)")
        print(f"{'='*60}")

        async def _emit(event: str, data: dict):
            if event_queue:
                await event_queue.put({"event": event, "data": data})

        # ── Phase 5: LangGraph path ──────────────────────────────────────────
        from config.settings import settings
        if settings.use_langgraph and not agent_id:
            try:
                from src.layer1_orchestration.graph import run_with_graph, is_available
                if is_available():
                    await _emit("status", {"message": "⚡ Using LangGraph stateful execution…", "phase": "planning"})
                    from src.layer5_observability.tracer import tracer
                    trace_id = tracer.start_trace(f"graph.{session_id}", user_id=user_id)
                    result_dict = await run_with_graph(
                        goal=goal,
                        session_id=session_id,
                        user_id=user_id,
                        user_roles=user_roles,
                        trace_id=trace_id,
                    )
                    await context_manager.append_history(session_id, "user", goal)
                    await context_manager.append_history(session_id, "assistant", result_dict.get("result", ""))
                    return result_dict
            except Exception as e:
                print(f"  [LangGraph] failed ({e}), falling back to linear loop")

        # ── Linear orchestrator path (original + Phase 1-4 enhancements) ────
        defn = None
        if agent_id:
            from src.layer2_agents.agent_store import agent_registry
            defn = agent_registry.get(agent_id)
            if not defn:
                raise ValueError(f"Agent '{agent_id}' not found")
            plan = TaskPlan(goal=goal, steps=[], agent_type=defn.archetype)
            await _emit("status", {"message": f"🤖 Using agent: {defn.name}", "phase": "routing"})
        else:
            await _emit("status", {"message": "🧠 Planning your request…", "phase": "planning"})
            plan = await self.planner.plan(goal)
            await _emit("status", {"message": f"📋 {len(plan.steps)} step(s) → agent: {plan.agent_type}", "phase": "planning"})

        agent = self.router.route(plan, agent_id=agent_id or f"{plan.agent_type}-{session_id}", defn=defn)
        await _emit("status", {"message": f"🔀 Routing to {type(agent).__name__}…", "phase": "routing"})

        input_data = {"task": goal, "goal": goal, "session_id": session_id}
        await _emit("status", {"message": "🛡 Running policy & auth checks…", "phase": "hooks"})

        # ── Phase 7: Inject semantic memories into system prompt ─────────────
        try:
            from src.layer6_infrastructure.memory import memory_manager
            memories = await memory_manager.inject_memories(goal=goal, user_id=user_id)
            if memories and hasattr(agent, 'system_prompt'):
                agent.system_prompt = agent.system_prompt + "\n\n" + memories
        except Exception:
            pass

        # ── Phase 10: Inject org coding standards into system prompt ─────────
        try:
            from src.layer4_hooks.standards_hook import standards_hook
            await standards_hook.on_pre_execute(agent, goal)
        except Exception:
            pass

        if use_feedback_loop:
            result, score = await self.feedback_loop.run_with_retry(
                agent, input_data, goal, user_id
            )
        else:
            result = await agent.run(input_data, user_id=user_id, user_roles=user_roles, event_queue=event_queue)
            score = None

        # ── Phase 7: Store result as memory ──────────────────────────────────
        try:
            from src.layer6_infrastructure.memory import memory_manager
            await memory_manager.store_memory(
                content=f"For goal '{goal[:80]}', agent produced: {str(result)[:200]}",
                user_id=user_id,
            )
        except Exception:
            pass

        await context_manager.append_history(session_id, "user", goal)
        await context_manager.append_history(session_id, "assistant", str(result))

        asyncio.create_task(db.insert_run({
            "run_id":     f"{agent_id or plan.agent_type}-{session_id}",
            "session_id": session_id,
            "agent_type": agent_id or plan.agent_type,
            "goal":       goal,
            "result":     result,
            "steps":      len(plan.steps),
            "eval_score": score,
            "success":    True,
        }))

        return {
            "session_id": session_id,
            "goal": goal,
            "agent_type": agent_id or plan.agent_type,
            "steps": len(plan.steps),
            "result": result,
            "eval_score": score,
            "trace_id": "",   # filled by tracer when Langfuse configured
        }

    async def fan_out(self, goals: list[str], user_id: str = "system") -> list[dict]:
        """Execute multiple goals concurrently (fan-out pattern)."""
        print(f"\n  🌐 Fan-out: running {len(goals)} goals concurrently…")
        tasks = [self.run(goal, user_id=user_id) for goal in goals]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        return [r if not isinstance(r, Exception) else {"error": str(r)} for r in results]
