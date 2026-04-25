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


# ─────────────────────────────────────────────────────────────────────────────
# SkillGroup — display/organisation container for related skills
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SkillGroup:
    """
    A named group of related skills shown as a single collapsible card in the UI.
    Groups are display-only: agents still call individual skill names.
    Define one per skill file and register via skill_group_registry.register().
    """
    id: str               # unique key, e.g. "github", "keycloak"
    label: str            # display label, e.g. "GitHub Integration"
    icon: str             # emoji icon
    description: str = ""
    category: str = "custom"        # developer-tools | communication | data | ai | cloud | custom | builtin
    connector_type: str = ""        # "github" | "jira" | "" — links to connector template
    members: list = field(default_factory=list)    # ordered list of skill names
    tags: list = field(default_factory=list)
    source: str = "python"          # python | user-defined
    version: str = "1.0.0"

    def to_dict(self) -> dict:
        return {
            "id":             self.id,
            "label":          self.label,
            "icon":           self.icon,
            "description":    self.description,
            "category":       self.category,
            "connector_type": self.connector_type,
            "members":        self.members,
            "tags":           self.tags,
            "source":         self.source,
            "version":        self.version,
        }


class SkillGroupRegistry:
    """
    Central registry for all SkillGroups.
    Singleton exposed as skill_group_registry.
    """

    def __init__(self):
        self._groups: dict[str, SkillGroup] = {}

    def register(self, group: SkillGroup):
        self._groups[group.id] = group

    def get(self, group_id: str) -> SkillGroup | None:
        return self._groups.get(group_id)

    def list_groups(self) -> list[dict]:
        return [g.to_dict() for g in self._groups.values()]

    def group_for_skill(self, skill_name: str) -> str | None:
        """Return the group id that owns skill_name, or None."""
        for g in self._groups.values():
            if skill_name in g.members:
                return g.id
        return None

    def as_grouped(self, skills: list[dict]) -> list[dict]:
        """
        Given a flat list of skill dicts, return a list of group dicts each
        carrying a 'skills' list of its members (in declaration order).
        Skills not in any group are collected into __ungrouped__.
        """
        skill_map = {s["name"]: s for s in skills}
        result = []
        accounted: set[str] = set()

        for g in self._groups.values():
            member_skills = [skill_map[m] for m in g.members if m in skill_map]
            if not member_skills:
                continue
            d = g.to_dict()
            d["skills"]      = member_skills
            d["skill_count"] = len(member_skills)
            result.append(d)
            accounted.update(g.members)

        # Ungrouped skills — shown at bottom of UI
        ungrouped = [s for s in skills if s["name"] not in accounted]
        if ungrouped:
            result.append({
                "id":             "__ungrouped__",
                "label":          "Other Skills",
                "icon":           "⚙️",
                "description":    "Skills not assigned to a group",
                "category":       "custom",
                "connector_type": "",
                "members":        [s["name"] for s in ungrouped],
                "tags":           [],
                "source":         "mixed",
                "version":        "—",
                "skills":         ungrouped,
                "skill_count":    len(ungrouped),
            })
        return result


# Singleton
skill_group_registry = SkillGroupRegistry()


# ─────────────────────────────────────────────────────────────────────────────
# SkillDefinition
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SkillDefinition:
    name: str
    description: str
    fn: Callable
    schema: dict        # JSON schema for tool-call
    version: str = "1.0.0"
    signed: bool = False   # True for marketplace plugins
    # Store metadata (optional — only set for non-Python skills)
    category: str = "custom"
    source_type: str = "python"   # python | ui-built | openapi | doc-extracted | ai-generated | mcp
    icon: str = "⚙️"
    connector_id: str | None = None
    group_id: str | None = None    # which SkillGroup this belongs to
    tags: list = None
    status: str = "active"   # active | draft | deprecated

    def __post_init__(self):
        if self.tags is None:
            self.tags = []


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
        """Execute a registered skill by name. Records call count in Redis."""
        skill = self._skills.get(name)
        if not skill:
            raise ValueError(f"Skill '{name}' not found. Available: {list(self._skills.keys())}")
        # Fire-and-forget analytics counter (never blocks execution)
        try:
            from src.layer6_infrastructure.cache import cache
            if cache.available:
                import asyncio
                asyncio.create_task(cache._redis.incr(f"skill:calls:{name}"))
        except Exception:
            pass
        if inspect.iscoroutinefunction(skill.fn):
            return await skill.fn(**arguments)
        return skill.fn(**arguments)

    def list_skills(self) -> list[str]:
        return list(self._skills.keys())

    def list_skills_full(self, include_internal: bool = False) -> list[dict]:
        """Return all skill definitions as dicts (for store API).
        By default excludes internal sub-skills (status='internal').
        """
        result = []
        for s in self._skills.values():
            if not include_internal and s.status == "internal":
                continue
            input_schema = s.schema.get("input_schema", {})
            properties   = input_schema.get("properties", {})
            required_set = set(input_schema.get("required", []))
            # Rich parameter objects — drive the UI input boxes in the Test Sandbox
            parameters = [
                {
                    "name":        param_name,
                    "type":        prop.get("type", "string"),
                    "required":    param_name in required_set,
                    "description": prop.get("description", param_name),
                }
                for param_name, prop in properties.items()
            ]
            result.append({
                "name":         s.name,
                "description":  s.description,
                "version":      s.version,
                "category":     s.category,
                "source_type":  s.source_type,
                "icon":         s.icon,
                "connector_id": s.connector_id,
                "group_id":     s.group_id or skill_group_registry.group_for_skill(s.name),
                "tags":         s.tags or [],
                "status":       s.status,
                "params":       list(properties.keys()),       # flat list (legacy)
                "parameters":   parameters,                    # rich objects (UI inputs)
                "schema":       s.schema,
            })
        return result

    def unregister(self, name: str):
        """Remove a skill from the registry (for dynamic skills only)."""
        self._skills.pop(name, None)


# Singleton registry
skill_registry = SkillRegistry()


# ── @skill decorator ─────────────────────────────────────────────────────────

def skill(
    name: str,
    description: str,
    version: str = "1.0.0",
    category: str = "custom",
    icon: str = "⚙️",
    internal: bool = False,   # True = hidden from Skill Store UI; still callable by agents
    group: str | None = None, # SkillGroup id, e.g. "github", "keycloak"
    tags: list | None = None,
):
    """
    Decorator that registers a function as an agent skill.
    Auto-generates the JSON tool schema from type annotations.

    Usage:
        @skill(name="fetch_jira", description="Fetch a Jira ticket by key")
        async def fetch_jira(key: str) -> dict:
            ...

    Set internal=True for sub-skills that are called by a pipeline/agent internally
    and should NOT appear as top-level entries in the Skill Store UI.
    """
    def decorator(fn: Callable) -> Callable:
        schema = _build_schema(fn, name, description)
        skill_def = SkillDefinition(
            name=name,
            description=description,
            fn=fn,
            schema=schema,
            version=version,
            category=category,
            icon=icon,
            group_id=group,
            tags=tags or [],
            status="internal" if internal else "active",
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
