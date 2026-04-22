"""
layer3_skills/dynamic_runner.py

DynamicSkillRunner — executes non-Python skills at runtime.

When a doc-imported, OpenAPI-generated, UI-built, or AI-generated skill is
invoked, this runner reads its `implementation` block and executes it using
the appropriate strategy — HTTP call via a ConnectorProxy, a prompt to the
configured LLM, or a composite chain of other skills.

The LLM call path uses get_llm_provider() — fully pluggable, works with
Anthropic, OpenAI, and Ollama without any code changes.

Implementation types:
  http       → call an external REST API via ConnectorProxy
  prompt     → call the configured LLM with a user-defined system prompt
  composite  → call a sequence of other registered skills
  echo       → return arguments as-is (useful for UI-built test skills)
"""
from __future__ import annotations
import json
import re
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


class DynamicSkillRunner:
    """
    Builds async skill callables from SkillRecord.implementation dicts.
    Called by skill_store.py at install time and bootstrap time.
    """

    def make_fn(self, record):
        """
        Return an async callable that, when called with **kwargs,
        executes the skill according to its implementation spec.
        """
        impl = record.implementation
        impl_type = impl.get("type", "echo")
        skill_name = record.name

        if impl_type == "http":
            return self._make_http_fn(skill_name, impl)
        elif impl_type == "prompt":
            return self._make_prompt_fn(skill_name, impl)
        elif impl_type == "composite":
            return self._make_composite_fn(skill_name, impl)
        else:
            return self._make_echo_fn(skill_name)

    # ── HTTP ──────────────────────────────────────────────────────────────────

    def _make_http_fn(self, skill_name: str, impl: dict):
        connector_id = impl.get("connector_id", "")
        method = impl.get("method", "POST").upper()
        path_tpl = impl.get("path", "")
        body_tpl = impl.get("body_template", {})
        params_tpl = impl.get("params_template", {})

        async def _http_skill(**kwargs) -> str:
            from src.layer6_infrastructure.connector_manager import connector_manager
            proxy = connector_manager.get_proxy(connector_id)
            path = _render(path_tpl, kwargs)
            if method == "GET":
                params = {k: _render(str(v), kwargs) for k, v in params_tpl.items()}
                result = await proxy.get(path, params=params)
            elif method == "PUT":
                body = _render_dict(body_tpl, kwargs)
                result = await proxy.put(path, data=body)
            elif method == "DELETE":
                result = await proxy.delete(path)
            else:
                body = _render_dict(body_tpl, kwargs)
                result = await proxy.post(path, data=body)
            return json.dumps(result, indent=2, default=str)

        _http_skill.__name__ = skill_name
        return _http_skill

    # ── Prompt (LLM call) ─────────────────────────────────────────────────────

    def _make_prompt_fn(self, skill_name: str, impl: dict):
        system_prompt = impl.get("system_prompt", "You are a helpful AI assistant.")
        user_template = impl.get("user_template", "{input}")
        max_tokens = impl.get("max_tokens", 2048)

        async def _prompt_skill(**kwargs) -> str:
            # Always uses get_llm_provider() — never imports Anthropic/OpenAI directly
            from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
            llm = get_llm_provider()
            user_msg = _render(user_template, kwargs)
            response = await llm.complete(
                messages=[LLMMessage(role="user", content=user_msg)],
                system=system_prompt,
                max_tokens=max_tokens,
            )
            return response.content or "(no response)"

        _prompt_skill.__name__ = skill_name
        return _prompt_skill

    # ── Composite (chain skills) ──────────────────────────────────────────────

    def _make_composite_fn(self, skill_name: str, impl: dict):
        steps = impl.get("steps", [])  # [{skill, input_map, output_key}]

        async def _composite_skill(**kwargs) -> str:
            from src.layer3_skills.registry import skill_registry
            context = dict(kwargs)
            results = []
            for step in steps:
                step_skill = step.get("skill", "")
                # Map context variables to this step's parameters
                input_map = step.get("input_map", {})
                step_args = {k: context.get(v, v) for k, v in input_map.items()}
                if not step_args:
                    step_args = context
                try:
                    result = await skill_registry.invoke(step_skill, step_args)
                    output_key = step.get("output_key", f"step_{step_skill}")
                    context[output_key] = result
                    results.append(f"[{step_skill}]: {str(result)[:300]}")
                except Exception as e:
                    results.append(f"[{step_skill}] ERROR: {e}")
            return "\n".join(results)

        _composite_skill.__name__ = skill_name
        return _composite_skill

    # ── Echo (passthrough, for testing) ───────────────────────────────────────

    def _make_echo_fn(self, skill_name: str):
        async def _echo_skill(**kwargs) -> str:
            return json.dumps({"skill": skill_name, "received": kwargs}, indent=2)
        _echo_skill.__name__ = skill_name
        return _echo_skill


# ─────────────────────────────────────────────────────────────────────────────
# Template helpers
# ─────────────────────────────────────────────────────────────────────────────

def _render(template: str, context: dict) -> str:
    """Replace {param_name} placeholders with values from context."""
    def replacer(m):
        key = m.group(1)
        return str(context.get(key, m.group(0)))
    return re.sub(r"\{(\w+)\}", replacer, template)


def _render_dict(template: Any, context: dict) -> Any:
    """Recursively render placeholders in a nested dict/list."""
    if isinstance(template, str):
        return _render(template, context)
    if isinstance(template, dict):
        return {k: _render_dict(v, context) for k, v in template.items()}
    if isinstance(template, list):
        return [_render_dict(item, context) for item in template]
    return template
