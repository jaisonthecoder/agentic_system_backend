"""
layer4_hooks/standards_hook.py

Phase 10 — Developer Standards Engine.

Loads org coding standards from Postgres and injects them into every
agent's system prompt before execution. This guarantees every generated
artifact (code, PR reviews, architecture docs) follows org policies.

Standards are defined via POST /api/v1/standards and stored in Postgres.
They are loaded at startup + cached. Cache is invalidated on POST/DELETE.

Examples of standards injected:
  - "Always use TypeScript strict mode with no implicit any"
  - "All APIs must have OpenAPI documentation with examples"
  - "Python code must use type annotations on all public functions"
  - "Use kebab-case for REST endpoint paths"
"""
from __future__ import annotations
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─────────────────────────────────────────────────────────────────────────────
# Standards cache — loaded from Postgres at startup, invalidated on writes
# ─────────────────────────────────────────────────────────────────────────────

_standards_cache: list[dict] | None = None


async def _load_standards() -> list[dict]:
    global _standards_cache
    if _standards_cache is not None:
        return _standards_cache
    try:
        from src.layer6_infrastructure.db import db
        if not db.available:
            return []
        rows = await db._pool.fetch(
            "SELECT name, language, rule, severity FROM coding_standards ORDER BY created_at DESC"
        )
        _standards_cache = [dict(r) for r in rows]
    except Exception:
        _standards_cache = []
    return _standards_cache


def invalidate_standards_cache():
    """Call this after POST/DELETE to /api/v1/standards."""
    global _standards_cache
    _standards_cache = None


async def build_standards_prompt(language: str = "any") -> str:
    """
    Build a system prompt section from the org's coding standards.
    Filters by language (includes 'any' standards always).

    language: "typescript" | "python" | "csharp" | "any"
    """
    standards = await _load_standards()
    if not standards:
        return ""

    relevant = [
        s for s in standards
        if s["language"] in ("any", language)
    ]
    if not relevant:
        return ""

    lines = ["## Org Coding Standards (follow these in all outputs):"]
    for s in relevant:
        severity_marker = "**[REQUIRED]**" if s["severity"] == "required" else "[preferred]"
        lines.append(f"- {severity_marker} {s['name']}: {s['rule']}")

    return "\n".join(lines)


class StandardsHook:
    """
    Layer 4 hook that injects coding standards into every agent run.
    Called by base_agent.py in the pre-execution hook chain.
    """

    async def on_pre_execute(self, agent, goal: str):
        """
        Inject org standards into the agent's system_prompt before execution.
        Language is inferred from the goal text (best-effort).
        """
        language = self._detect_language(goal)
        standards_prompt = await build_standards_prompt(language=language)
        if standards_prompt and hasattr(agent, "system_prompt"):
            agent.system_prompt = agent.system_prompt.rstrip() + "\n\n" + standards_prompt

    @staticmethod
    def _detect_language(goal: str) -> str:
        """Infer target language from goal text."""
        goal_lower = goal.lower()
        if any(kw in goal_lower for kw in ["typescript", "ts", "react", "next.js", "angular"]):
            return "typescript"
        if any(kw in goal_lower for kw in ["python", "fastapi", "django", "flask"]):
            return "python"
        if any(kw in goal_lower for kw in ["c#", "csharp", ".net", "dotnet", "asp.net"]):
            return "csharp"
        if any(kw in goal_lower for kw in ["java", "spring"]):
            return "java"
        return "any"


standards_hook = StandardsHook()
