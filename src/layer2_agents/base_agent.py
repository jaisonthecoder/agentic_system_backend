"""
layer2_agents/base_agent.py

Abstract base agent + all four archetypes:
  - AutonomousAgent   (long-horizon, unattended)
  - AssistantAgent    (interactive chat)
  - PipelineAgent     (deterministic DAG steps)
  - EventDrivenAgent  (reactive to triggers)
"""
from __future__ import annotations
import asyncio
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer3_skills.registry import skill_registry
from src.layer4_hooks.hook_engine import hook_engine, AgentContext
from src.layer5_observability.tracer import tracer, metrics_collector
from src.layer5_observability.policy_engine import policy_engine
from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage


# ─────────────────────────────────────────────────────────────────────────────
# Base Agent
# ─────────────────────────────────────────────────────────────────────────────

class BaseAgent(ABC):
    """
    Every agent archetype extends this.
    Provides the agentic loop: reason → tool-call → observe → repeat.
    Hook execution is automatic at each lifecycle point.
    """

    MAX_ITERATIONS = 10

    def __init__(self, agent_id: str, system_prompt: str = "You are a helpful AI agent.", defn=None):
        self.agent_id = agent_id
        self._defn = defn   # AgentDefinition | None
        # Use stored system_prompt if a definition is provided
        self.system_prompt = (defn.system_prompt if defn and defn.system_prompt else system_prompt)
        self.llm = get_llm_provider()

    async def run(self, input_data: dict, user_id: str = "system", user_roles: list[str] = None, event_queue: asyncio.Queue | None = None) -> Any:
        self._event_queue: asyncio.Queue | None = event_queue
        run_id = uuid.uuid4().hex[:8]
        ctx = AgentContext(
            agent_id=self.agent_id,
            user_id=user_id,
            run_id=run_id,
            input=input_data,
            user_roles=user_roles or ["USER"],
        )
        metrics = metrics_collector.new_run(self.agent_id)
        trace_id = tracer.start_trace(self.agent_id)

        with tracer.span(trace_id, "agent.run", agent_id=self.agent_id):
            try:
                # ── Layer 4: Pre-hooks ─────────────────────────────────────
                with tracer.span(trace_id, "hooks.pre"):
                    await hook_engine.fire("pre", ctx)

                # ── Layer 4: Mid-hooks ─────────────────────────────────────
                with tracer.span(trace_id, "hooks.mid"):
                    await hook_engine.fire("mid", ctx)

                # ── Layer 5: Policy & PII guardrail ───────────────────────
                with tracer.span(trace_id, "policy.check"):
                    goal_text = ctx.input.get("task", ctx.input.get("goal", ""))
                    policy = policy_engine.check(goal_text)
                    if not policy.allowed:
                        raise PermissionError(f"Policy blocked: {policy.reason}")
                    if policy.modified_input:
                        ctx.input = {**ctx.input, "task": policy.modified_input, "goal": policy.modified_input}
                        print(f"  [Policy] ℹ PII redacted in input for run {ctx.run_id}")

                # ── Layer 2: Core execution ────────────────────────────────
                with tracer.span(trace_id, "agent.execute"):
                    result = await self.execute(ctx, trace_id, metrics)

                # ── Layer 4: Post-hooks ────────────────────────────────────
                with tracer.span(trace_id, "hooks.post"):
                    await hook_engine.fire("post", ctx, result)

                metrics.finish(success=True)
                return result

            except Exception as exc:
                await hook_engine.fire("error", ctx, error=exc)
                metrics.finish(success=False, error=str(exc))
                raise

        tracer.print_trace(trace_id)

    @abstractmethod
    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> Any: ...

    async def _agentic_loop(
        self,
        messages: list[LLMMessage],
        trace_id: str,
        metrics,
        skill_names: list[str] | None = None,
    ) -> str:
        """
        Core ReAct loop: LLM reasons → calls tools → observes results → repeats.
        Terminates when LLM returns end_turn (no more tool calls).
        """
        tools = skill_registry.as_tools()
        # Respect allowed_skills from AgentDefinition ([] means all skills allowed)
        effective_skill_names = skill_names
        if self._defn and self._defn.allowed_skills:
            effective_skill_names = self._defn.allowed_skills
        if effective_skill_names:
            tools = [t for t in tools if t["name"] in effective_skill_names]

        # Respect max_iterations from AgentDefinition
        max_iter = (self._defn.max_iterations if self._defn else self.MAX_ITERATIONS)

        for iteration in range(max_iter):
            with tracer.span(trace_id, f"llm.call.{iteration}", provider=self.llm.provider_name):
                response = await self.llm.complete(
                    messages=messages,
                    tools=tools or None,
                    system=self.system_prompt,
                )
                metrics.llm_calls += 1
                metrics.input_tokens += response.input_tokens
                metrics.output_tokens += response.output_tokens
                metrics.cost_usd += response.cost_usd

            # Record structured LLM generation in Langfuse (Phase 2)
            tracer.record_llm_call(
                trace_id=trace_id,
                name=f"llm.call.{iteration}",
                model=response.model_used or self.llm.provider_name,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                cost_usd=response.cost_usd,
                output_content=response.content,
            )

            if response.stop_reason == "end_turn" or not response.tool_calls:
                return response.content

            # Process tool calls
            tool_results = []
            for tc in response.tool_calls:
                metrics.tool_calls += 1
                with tracer.span(trace_id, f"tool.{tc.name}", tool=tc.name, args=str(tc.arguments)[:100]):
                    print(f"    🔧 Calling skill: {tc.name}({tc.arguments})")
                    try:
                        result = await skill_registry.invoke(tc.name, tc.arguments)
                    except Exception as e:
                        result = f"ERROR calling {tc.name}: {e}"
                # Emit real-time tool call event to SSE stream
                _queue = getattr(self, "_event_queue", None)
                if _queue:
                    await _queue.put({
                        "event": "tool_call",
                        "data": {
                            "name": tc.name,
                            "args": str(tc.arguments)[:200],
                            "result": str(result)[:300],
                        },
                    })
                tool_results.append({"tool_use_id": tc.id, "type": "tool_result", "content": str(result)})

            # Feed results back into conversation
            messages.append(LLMMessage(role="assistant", content=response.content or
                [{"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments}
                 for tc in response.tool_calls]))
            messages.append(LLMMessage(role="user", content=tool_results))

        return "Max iterations reached."


# ─────────────────────────────────────────────────────────────────────────────
# Archetype 1: Autonomous Agent
# ─────────────────────────────────────────────────────────────────────────────

class AutonomousAgent(BaseAgent):
    """
    Long-horizon, unattended execution.
    Use case: Code review, PR analysis, test runs, deployments.
    """

    def __init__(self, agent_id: str = "autonomous", defn=None):
        super().__init__(
            agent_id=agent_id,
            system_prompt=(
                "You are an autonomous AI agent that completes tasks without human intervention. "
                "Use the available tools to gather information and produce a thorough result. "
                "Think step by step before acting."
            ),
            defn=defn,
        )

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> Any:
        task = ctx.input.get("task", "")
        messages = [LLMMessage(role="user", content=task)]
        return await self._agentic_loop(messages, trace_id, metrics)


# ─────────────────────────────────────────────────────────────────────────────
# Archetype 2: Assistant Agent
# ─────────────────────────────────────────────────────────────────────────────

class AssistantAgent(BaseAgent):
    """
    Interactive, real-time dialogue with the user.
    Maintains conversation history across turns.
    """

    def __init__(self, agent_id: str = "assistant", defn=None):
        super().__init__(
            agent_id=agent_id,
            system_prompt=(
                "You are a helpful assistant. Answer clearly and concisely. "
                "Use tools when you need to look up information."
            ),
            defn=defn,
        )
        self._history: list[LLMMessage] = []

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> Any:
        user_message = ctx.input.get("message", "")
        self._history.append(LLMMessage(role="user", content=user_message))
        result = await self._agentic_loop(list(self._history), trace_id, metrics)
        self._history.append(LLMMessage(role="assistant", content=result))
        return result

    def reset(self):
        self._history.clear()


# ─────────────────────────────────────────────────────────────────────────────
# Archetype 3: Pipeline Agent (DAG-backed)
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class PipelineStep:
    name: str
    skill_name: str
    arguments_template: dict   # may contain {input.field} placeholders
    depends_on: list[str] = field(default_factory=list)


class PipelineAgent(BaseAgent):
    """
    Deterministic, ordered workflow execution.
    Steps run in dependency order; independent steps run concurrently.
    """

    def __init__(self, agent_id: str, steps: list[PipelineStep], defn=None):
        super().__init__(agent_id=agent_id, system_prompt="Pipeline execution agent.", defn=defn)
        self.steps = steps

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        results: dict[str, Any] = {}
        completed: set[str] = set()

        # Topological execution
        remaining = list(self.steps)
        while remaining:
            # Find steps whose dependencies are all done
            ready = [s for s in remaining if all(d in completed for d in s.depends_on)]
            if not ready:
                raise RuntimeError(f"Circular dependency or missing step in pipeline '{self.agent_id}'")

            # Run ready steps concurrently (fan-out)
            async def run_step(step: PipelineStep):
                args = self._resolve_args(step.arguments_template, ctx.input, results)
                with tracer.span(trace_id, f"pipeline.step.{step.name}"):
                    print(f"    ⛓ Pipeline step: {step.name} → {step.skill_name}")
                    result = await skill_registry.invoke(step.skill_name, args)
                    metrics.tool_calls += 1
                    return step.name, result

            step_results = await asyncio.gather(*[run_step(s) for s in ready])
            for name, result in step_results:
                results[name] = result
                completed.add(name)
            remaining = [s for s in remaining if s.name not in completed]

        return results

    @staticmethod
    def _resolve_args(template: dict, input_data: dict, step_results: dict) -> dict:
        """Substitute {input.key} and {steps.name} placeholders."""
        resolved = {}
        for k, v in template.items():
            if isinstance(v, str) and v.startswith("{input."):
                field = v[7:-1]
                resolved[k] = input_data.get(field, v)
            elif isinstance(v, str) and v.startswith("{steps."):
                parts = v[7:-1].split(".")
                step_result = step_results.get(parts[0], {})
                resolved[k] = step_result if len(parts) == 1 else str(step_result)
            else:
                resolved[k] = v
        return resolved


# ─────────────────────────────────────────────────────────────────────────────
# Archetype 4: Event-Driven Agent
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class EventTrigger:
    event_type: str       # "pr_opened" | "alert_fired" | "cron" | "webhook"
    filter_fn: Any = None  # optional predicate


class EventDrivenAgent(BaseAgent):
    """
    Reactive agent that wakes up on system events.
    """

    def __init__(self, agent_id: str, triggers: list[EventTrigger], handler_prompt: str, defn=None):
        super().__init__(agent_id=agent_id, system_prompt=handler_prompt, defn=defn)
        self.triggers = triggers

    def matches(self, event: dict) -> bool:
        """Check if an incoming event should activate this agent."""
        for trigger in self.triggers:
            if event.get("type") == trigger.event_type:
                if trigger.filter_fn is None or trigger.filter_fn(event):
                    return True
        return False

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> Any:
        event = ctx.input.get("event", {})
        prompt = f"Handle this event: {event}\n\nRespond with the appropriate action taken."
        messages = [LLMMessage(role="user", content=prompt)]
        return await self._agentic_loop(messages, trace_id, metrics)
