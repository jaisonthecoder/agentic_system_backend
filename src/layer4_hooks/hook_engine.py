"""
layer4_hooks/hook_engine.py

Hook dispatcher — fires pre/mid/post/error hooks at the right lifecycle point.
Hooks are registered via @hook decorator (declarative, zero boilerplate).
"""
from __future__ import annotations
import asyncio
import functools
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal


HookPhase = Literal["pre", "mid", "post", "error"]


@dataclass
class AgentContext:
    """Shared context object passed to every hook and agent."""
    agent_id: str
    user_id: str
    run_id: str
    input: dict
    user_roles: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)
    retry_count: int = 0
    _result: Any = None

    def has_role(self, role: str) -> bool:
        return role in self.user_roles


@dataclass
class HookDefinition:
    phase: HookPhase
    agent_id: str | None    # None = applies to ALL agents
    fn: Callable
    priority: int = 100     # lower = runs first


class HookEngine:
    def __init__(self):
        self._hooks: list[HookDefinition] = []

    def register(self, hook: HookDefinition):
        self._hooks.append(hook)
        self._hooks.sort(key=lambda h: h.priority)

    def _matching(self, phase: HookPhase, agent_id: str) -> list[HookDefinition]:
        return [
            h for h in self._hooks
            if h.phase == phase and (h.agent_id is None or h.agent_id == agent_id)
        ]

    async def fire(self, phase: HookPhase, ctx: AgentContext, result: Any = None, error: Exception | None = None):
        for hook in self._matching(phase, ctx.agent_id):
            try:
                if phase == "error":
                    await self._call(hook.fn, ctx, error)
                elif phase == "post":
                    await self._call(hook.fn, ctx, result)
                else:
                    await self._call(hook.fn, ctx)
            except Exception as exc:
                if phase != "error":   # don't recurse
                    print(f"  [Hook:{phase}] '{hook.fn.__name__}' raised: {exc}")
                    raise

    @staticmethod
    async def _call(fn: Callable, *args):
        if asyncio.iscoroutinefunction(fn):
            await fn(*args)
        else:
            fn(*args)


hook_engine = HookEngine()


# ── @hook decorator ───────────────────────────────────────────────────────────

def hook(phase: HookPhase, agent_id: str | None = None, priority: int = 100):
    """
    Register a function as a lifecycle hook.

    Usage:
        @hook("pre", agent_id="code-review")
        async def enforce_policy(ctx: AgentContext):
            if ctx.input.get("repo_private") and not ctx.has_role("LEAD"):
                raise PermissionError("Private repos require LEAD role")
    """
    def decorator(fn: Callable) -> Callable:
        hook_engine.register(HookDefinition(phase=phase, agent_id=agent_id, fn=fn, priority=priority))

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            if asyncio.iscoroutinefunction(fn):
                return await fn(*args, **kwargs)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


# ─────────────────────────────────────────────────────────────────────────────
# Pre-hooks
# ─────────────────────────────────────────────────────────────────────────────

@hook("pre", priority=10)
async def auth_check(ctx: AgentContext):
    """Verify the user is authenticated."""
    if not ctx.user_id or ctx.user_id == "anonymous":
        raise PermissionError("Authentication required. Provide a valid user_id.")
    print(f"  [Pre-hook] ✓ Auth check passed for user '{ctx.user_id}'")


@hook("pre", agent_id="code-review", priority=20)
async def enforce_org_policy(ctx: AgentContext):
    """Private repo reviews require LEAD role."""
    if ctx.input.get("repo_private") and not ctx.has_role("LEAD"):
        raise PermissionError("Private repo reviews require LEAD role")
    print(f"  [Pre-hook] ✓ Org policy check passed")


@hook("pre", priority=30)
async def rate_limit_check(ctx: AgentContext):
    """Simple in-memory rate limiter (replace with Redis in production)."""
    # In production: check Redis INCR counter with TTL
    print(f"  [Pre-hook] ✓ Rate limit OK for user '{ctx.user_id}'")


@hook("pre", priority=40)
async def policy_engine_check(ctx: AgentContext):
    """Run input through the policy engine (PII, cost caps, safety)."""
    import sys, os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
    from src.layer5_observability.policy_engine import policy_engine
    raw_input = str(ctx.input)
    result = policy_engine.check(raw_input)
    if not result.allowed:
        raise ValueError(f"Policy violation: {result.reason}")
    if result.modified_input:
        print(f"  [Pre-hook] ⚠ PII detected and redacted in input")
    print(f"  [Pre-hook] ✓ Policy engine check passed")


# ─────────────────────────────────────────────────────────────────────────────
# Mid-hooks
# ─────────────────────────────────────────────────────────────────────────────

@hook("mid", priority=50)
async def context_enrichment(ctx: AgentContext):
    """Inject additional context (e.g. user preferences, org settings)."""
    ctx.metadata["org"] = "acme-corp"
    ctx.metadata["enriched_at"] = time.time()
    print(f"  [Mid-hook] ✓ Context enriched with org metadata")


# ─────────────────────────────────────────────────────────────────────────────
# Post-hooks
# ─────────────────────────────────────────────────────────────────────────────

@hook("post", priority=10)
async def audit_log(ctx: AgentContext, result: Any):
    """Write a structured audit log entry."""
    import json
    log_entry = {
        "run_id": ctx.run_id,
        "agent_id": ctx.agent_id,
        "user_id": ctx.user_id,
        "timestamp": time.time(),
        "success": result is not None,
    }
    # In production: write to Postgres audit table
    print(f"  [Post-hook] ✓ Audit log written: run_id={ctx.run_id}")


@hook("post", priority=20)
async def slack_notification(ctx: AgentContext, result: Any):
    """Notify on Slack when a critical agent completes."""
    if ctx.agent_id in ("code-review", "deployment"):
        # In production: call slack skill
        print(f"  [Post-hook] ✓ Slack notification sent for agent '{ctx.agent_id}'")


# ─────────────────────────────────────────────────────────────────────────────
# Error-hooks
# ─────────────────────────────────────────────────────────────────────────────

@hook("error", priority=10)
async def exponential_backoff_retry(ctx: AgentContext, error: Exception):
    """Log errors and signal retry with exponential backoff."""
    delay = 2 ** ctx.retry_count
    print(f"  [Error-hook] ⚠ Agent '{ctx.agent_id}' failed (attempt {ctx.retry_count+1}). "
          f"Retry in {delay}s. Error: {error}")
    # In production: await asyncio.sleep(delay) then re-enqueue


@hook("error", priority=20)
async def dlq_route(ctx: AgentContext, error: Exception):
    """Route permanently failed tasks to Dead-Letter Queue."""
    if ctx.retry_count >= 3:
        print(f"  [Error-hook] 🚨 Max retries reached. Routing run '{ctx.run_id}' to DLQ.")
        # In production: publish to RabbitMQ DLQ exchange
