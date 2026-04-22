"""
layer3_skills/registry.py

Skill registry — the @skill decorator auto-generates JSON tool schemas
from Python type annotations, implementing the OpenAI function-calling pattern.
All registered skills are available to every agent.
"""
from __future__ import annotations
import inspect
import functools
from dataclasses import dataclass, field
from typing import Any, Callable, get_type_hints


@dataclass
class SkillDefinition:
    name: str
    description: str
    fn: Callable
    schema: dict        # JSON schema for tool-call
    version: str = "1.0.0"
    signed: bool = False   # True for marketplace plugins


class SkillRegistry:
    """
    Central registry for all skills.
    Exposes `as_tools()` which returns the tool list ready to pass to any LLM.
    """

    def __init__(self):
        self._skills: dict[str, SkillDefinition] = {}

    def register(self, skill: SkillDefinition):
        self._skills[skill.name] = skill

    def get(self, name: str) -> SkillDefinition | None:
        return self._skills.get(name)

    def as_tools(self) -> list[dict]:
        """Return all skills as Anthropic/OpenAI tool schemas."""
        return [s.schema for s in self._skills.values()]

    async def invoke(self, name: str, arguments: dict) -> Any:
        """Execute a registered skill by name."""
        skill = self._skills.get(name)
        if not skill:
            raise ValueError(f"Skill '{name}' not found. Available: {list(self._skills.keys())}")
        if inspect.iscoroutinefunction(skill.fn):
            return await skill.fn(**arguments)
        return skill.fn(**arguments)

    def list_skills(self) -> list[str]:
        return list(self._skills.keys())


# Singleton registry
skill_registry = SkillRegistry()


# ── @skill decorator ─────────────────────────────────────────────────────────

def skill(name: str, description: str, version: str = "1.0.0"):
    """
    Decorator that registers a function as an agent skill.
    Auto-generates the JSON tool schema from type annotations.

    Usage:
        @skill(name="fetch_jira", description="Fetch a Jira ticket by key")
        async def fetch_jira(key: str) -> dict:
            ...
    """
    def decorator(fn: Callable) -> Callable:
        schema = _build_schema(fn, name, description)
        skill_def = SkillDefinition(
            name=name,
            description=description,
            fn=fn,
            schema=schema,
            version=version,
        )
        skill_registry.register(skill_def)

        @functools.wraps(fn)
        async def wrapper(*args, **kwargs):
            if inspect.iscoroutinefunction(fn):
                return await fn(*args, **kwargs)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def _build_schema(fn: Callable, name: str, description: str) -> dict:
    """Generate Anthropic-compatible tool schema from function signature."""
    sig = inspect.signature(fn)
    hints = {}
    try:
        hints = get_type_hints(fn)
    except Exception:
        pass

    properties: dict[str, dict] = {}
    required: list[str] = []

    for param_name, param in sig.parameters.items():
        if param_name in ("self", "cls"):
            continue
        python_type = hints.get(param_name, str)
        json_type = _python_to_json_type(python_type)
        properties[param_name] = {"type": json_type, "description": f"Parameter: {param_name}"}
        if param.default is inspect.Parameter.empty:
            required.append(param_name)

    return {
        "name": name,
        "description": description,
        "input_schema": {
            "type": "object",
            "properties": properties,
            "required": required,
        },
    }


def _python_to_json_type(python_type) -> str:
    mapping = {
        str: "string", int: "integer", float: "number",
        bool: "boolean", list: "array", dict: "object",
    }
    return mapping.get(python_type, "string")
