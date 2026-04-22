"""
layer3_skills/skill_builder.py

SkillBuilder — AI-powered skill creation from multiple sources.

IMPORTANT: This module is 100% LLM-agnostic.
Every LLM call goes through get_llm_provider() which returns whichever
provider is configured in .env (anthropic | openai | ollama).
No SDK is imported directly. The same extraction prompt works on all models.

4 creation strategies:
  from_document    → .md / .txt / .pdf / plain text  → LLM extraction
  from_openapi     → OpenAPI 3.x YAML/JSON           → deterministic parsing (no LLM)
  from_description → plain English sentence          → LLM generation
  from_form        → UI form submission              → direct build (no LLM)

All strategies return list[SkillRecord] — the caller previews and calls
skill_store.install_many() to persist and register.
"""
from __future__ import annotations
import json
import re
import time
import uuid
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer3_skills.skill_store import SkillRecord


# ─────────────────────────────────────────────────────────────────────────────
# Prompts — identical structure for all LLMs
# All prompts end with "Output ONLY valid JSON, no other text."
# so the response can be reliably parsed regardless of which model responds.
# ─────────────────────────────────────────────────────────────────────────────

_EXTRACTION_PROMPT = """You are a skill extraction assistant for an AI agent system.
Analyze the document below and extract every action, operation, or procedure that
an AI agent could perform. Ignore sections that are purely informational.

For each action output a JSON object with EXACTLY this structure:
{{
  "name": "snake_case_name_max_30_chars",
  "description": "Clear one-line description (max 100 chars)",
  "category": "one of: developer-tools|communication|data|ai|cloud|custom",
  "icon": "single relevant emoji",
  "parameters": [
    {{
      "name": "param_name",
      "type": "string|integer|boolean|array|object",
      "required": true,
      "description": "what this parameter does"
    }}
  ],
  "implementation_hint": "brief note on how to implement (http|prompt|composite|echo)"
}}

Output a JSON array of these objects.
Output ONLY valid JSON. No explanation, no markdown fences, no other text.

Document:
{document}"""

_GENERATION_PROMPT = """You are a skill designer for an AI agent system.
The user wants a new skill described as: "{description}"

Generate a skill definition as a JSON array with ONE object with EXACTLY this structure:
{{
  "name": "snake_case_name_max_30_chars",
  "description": "Clear one-line description (max 100 chars)",
  "category": "one of: developer-tools|communication|data|ai|cloud|custom",
  "icon": "single relevant emoji",
  "parameters": [
    {{
      "name": "param_name",
      "type": "string|integer|boolean|array|object",
      "required": true,
      "description": "what this parameter does"
    }}
  ],
  "implementation_hint": "http|prompt|composite|echo",
  "system_prompt": "If implementation_hint is prompt: the system prompt to use. Otherwise empty string."
}}

Output ONLY valid JSON array. No explanation, no markdown fences, no other text."""


# ─────────────────────────────────────────────────────────────────────────────
# SkillBuilder
# ─────────────────────────────────────────────────────────────────────────────

class SkillBuilder:
    """
    All creation strategies return list[SkillRecord] as drafts.
    The caller sends these to skill_store.install_many() after user confirmation.
    """

    # ── Strategy 1: From Document (.md, .txt, .pdf, paste) ───────────────────

    async def from_document(self, content: str, filename: str = "document.md") -> list[SkillRecord]:
        """
        Extracts skills from any text document using the configured LLM.
        Works with Anthropic Claude, OpenAI GPT, Ollama — whichever is in .env.
        """
        # Truncate to avoid token limits — works with all model context sizes
        truncated = content[:6000]
        prompt = _EXTRACTION_PROMPT.format(document=truncated)

        raw = await _llm_call(prompt)
        skill_dicts = _parse_json_array(raw)

        records = []
        for d in skill_dicts:
            record = self._dict_to_record(d, source_type="doc-extracted")
            # Default implementation: echo (user can set connector in UI after install)
            hint = d.get("implementation_hint", "echo")
            record.implementation = _hint_to_impl(hint, d)
            records.append(record)
        return records

    # ── Strategy 2: From OpenAPI Spec (fully deterministic — no LLM) ─────────

    async def from_openapi(self, spec: dict | str, connector_id: str = "") -> list[SkillRecord]:
        """
        Parses an OpenAPI 3.x spec and generates one skill per endpoint.
        Deterministic — no LLM needed, no model-specific quirks.
        Accepts: dict (already parsed), JSON string, or YAML string.
        """
        if isinstance(spec, str):
            spec = _parse_spec(spec)

        records = []
        paths = spec.get("paths", {})
        info = spec.get("info", {})
        server_url = ""
        if spec.get("servers"):
            server_url = spec["servers"][0].get("url", "")

        for path, methods in paths.items():
            for method, op in methods.items():
                if method.lower() not in ("get", "post", "put", "patch", "delete"):
                    continue
                op_id = op.get("operationId", "")
                name = _to_snake(op_id or f"{method}_{path}")[:40]
                desc = (op.get("summary") or op.get("description") or f"{method.upper()} {path}")[:100]

                params = []
                # Path + query parameters
                for p in op.get("parameters", []):
                    if p.get("in") in ("path", "query"):
                        schema = p.get("schema", {})
                        params.append({
                            "name": p["name"],
                            "type": schema.get("type", "string"),
                            "required": p.get("required", p.get("in") == "path"),
                            "description": p.get("description", p["name"]),
                        })
                # Request body
                body = op.get("requestBody", {})
                if body:
                    content_schema = (
                        body.get("content", {})
                        .get("application/json", {})
                        .get("schema", {})
                    )
                    for prop_name, prop in content_schema.get("properties", {}).items():
                        required = prop_name in content_schema.get("required", [])
                        params.append({
                            "name": prop_name,
                            "type": prop.get("type", "string"),
                            "required": required,
                            "description": prop.get("description", prop_name),
                        })

                record = SkillRecord(
                    name=name,
                    description=desc,
                    category="custom",
                    source_type="openapi",
                    icon="🔗",
                    connector_id=connector_id or None,
                    parameters=params,
                    implementation={
                        "type": "http",
                        "method": method.upper(),
                        "path": path,
                        "connector_id": connector_id,
                        "body_template": {},
                    },
                )
                records.append(record)
        return records

    # ── Strategy 3: From Plain English Description (LLM-agnostic) ────────────

    async def from_description(self, description: str) -> list[SkillRecord]:
        """
        Generates a skill definition from a plain-English sentence.
        Uses get_llm_provider() — works with any configured model.
        """
        prompt = _GENERATION_PROMPT.format(description=description)
        raw = await _llm_call(prompt)
        skill_dicts = _parse_json_array(raw)

        records = []
        for d in skill_dicts:
            record = self._dict_to_record(d, source_type="ai-generated")
            hint = d.get("implementation_hint", "echo")
            record.implementation = _hint_to_impl(hint, d)
            records.append(record)
        return records

    # ── Strategy 4: From UI Form (direct, no LLM) ─────────────────────────────

    async def from_form(self, data: dict) -> SkillRecord:
        """
        Creates a skill directly from a UI form submission.
        No LLM involved — fully deterministic.

        data keys: name, description, category, icon, parameters[],
                   implementation_type (http|prompt|echo),
                   connector_id, system_prompt, path, method, body_template
        """
        impl_type = data.get("implementation_type", "echo")
        impl: dict = {"type": impl_type}

        if impl_type == "http":
            impl.update({
                "connector_id": data.get("connector_id", ""),
                "method": data.get("method", "POST"),
                "path": data.get("path", ""),
                "body_template": data.get("body_template", {}),
                "params_template": data.get("params_template", {}),
            })
        elif impl_type == "prompt":
            impl.update({
                "system_prompt": data.get("system_prompt", "You are a helpful assistant."),
                "user_template": data.get("user_template", "{input}"),
                "max_tokens": int(data.get("max_tokens", 2048)),
            })

        return SkillRecord(
            name=data["name"].lower().replace(" ", "_")[:40],
            description=data.get("description", ""),
            category=data.get("category", "custom"),
            source_type="ui-built",
            icon=data.get("icon", "⚙️"),
            connector_id=data.get("connector_id") or None,
            tags=data.get("tags", []),
            parameters=data.get("parameters", []),
            implementation=impl,
        )

    # ── Internal ──────────────────────────────────────────────────────────────

    def _dict_to_record(self, d: dict, source_type: str) -> SkillRecord:
        return SkillRecord(
            name=d.get("name", f"skill_{uuid.uuid4().hex[:6]}"),
            description=d.get("description", ""),
            category=d.get("category", "custom"),
            source_type=source_type,
            icon=d.get("icon", "⚙️"),
            tags=d.get("tags", []),
            parameters=d.get("parameters", []),
            implementation={},
        )


# ─────────────────────────────────────────────────────────────────────────────
# LLM helper — always LLM-agnostic
# ─────────────────────────────────────────────────────────────────────────────

async def _llm_call(prompt: str) -> str:
    """
    Call the configured LLM provider with a text prompt.
    Returns the raw text content of the response.
    Works identically with Anthropic, OpenAI, and Ollama.
    Never imports any provider SDK directly.
    """
    from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
    llm = get_llm_provider()
    response = await llm.complete(
        messages=[LLMMessage(role="user", content=prompt)],
        system="You are a precise JSON generator. Output only valid JSON, nothing else.",
        max_tokens=4096,
    )
    return response.content or "[]"


# ─────────────────────────────────────────────────────────────────────────────
# Parsing helpers
# ─────────────────────────────────────────────────────────────────────────────

def _parse_json_array(raw: str) -> list[dict]:
    """
    Parse the LLM response as a JSON array.
    Handles models that wrap output in markdown fences or add extra text.
    """
    # Strip markdown fences if present (some models add them despite instructions)
    clean = re.sub(r"```(?:json)?\s*", "", raw).strip()
    clean = clean.rstrip("`").strip()

    # Extract the first JSON array in the response
    match = re.search(r"\[.*\]", clean, re.DOTALL)
    if match:
        clean = match.group(0)

    try:
        result = json.loads(clean)
        if isinstance(result, list):
            return result
        if isinstance(result, dict):
            return [result]
    except json.JSONDecodeError:
        pass
    return []


def _parse_spec(raw: str) -> dict:
    """Parse OpenAPI spec from JSON or YAML string."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    try:
        import yaml
        return yaml.safe_load(raw)
    except Exception:
        pass
    return {}


def _to_snake(s: str) -> str:
    """Convert camelCase, PascalCase, or path string to snake_case."""
    s = re.sub(r"[/{}-]", "_", s)
    s = re.sub(r"([A-Z])", r"_\1", s).lower()
    s = re.sub(r"_+", "_", s).strip("_")
    return s


def _hint_to_impl(hint: str, d: dict) -> dict:
    """Convert implementation_hint from LLM extraction to an impl dict."""
    if hint == "prompt":
        return {
            "type": "prompt",
            "system_prompt": d.get("system_prompt", "You are a helpful AI assistant."),
            "user_template": "{input}",
            "max_tokens": 2048,
        }
    if hint == "http":
        return {
            "type": "http",
            "method": "POST",
            "path": "",
            "connector_id": "",
            "body_template": {},
        }
    return {"type": "echo"}


# Singleton
skill_builder = SkillBuilder()
