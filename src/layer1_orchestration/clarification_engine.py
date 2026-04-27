"""
layer1_orchestration/clarification_engine.py

ClarificationEngine — interactive parameter collection before skill execution.

When a developer types a vague goal like "I want to add a Next.js project",
the engine:
  1. Matches the goal to the closest registered skill(s)
  2. Identifies which required parameters are missing from the goal
  3. Returns a structured clarification request with questions + field types
  4. Stores the pending state in Redis (or in-memory fallback) until answered
  5. Once answered, continues the run with the collected parameters injected

Used by:
  - POST /api/v1/run/stream  → emits `needs_input` SSE event
  - POST /api/v1/run/clarify → receives developer answers and resumes run
  - MCP tool `suggest_skill`  → returns parameter questions to IDE assistant

Session lifecycle:
  clarification_engine.check(goal, session_id)
    → ClarificationNeeded(questions=[...], session_id=..., matched_skill=...)
  Developer answers
  clarification_engine.resolve(session_id, answers)
    → enriched_goal  (original goal + parameters merged)
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer3_skills.registry import skill_registry


# ─────────────────────────────────────────────────────────────────────────────
# Data models
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class ClarificationQuestion:
    """One parameter that needs to be collected from the developer."""
    key: str                         # parameter name, e.g. "output_dir"
    label: str                       # human-readable label, e.g. "Output directory"
    description: str                 # tooltip / help text
    type: str = "string"             # string | number | boolean | select
    required: bool = True
    options: list[str] = field(default_factory=list)   # for type=select
    placeholder: str = ""            # example value shown in UI
    default: str = ""                # pre-filled default


@dataclass
class ClarificationNeeded:
    """Returned when the engine needs more information before running."""
    session_id: str
    matched_skill: str               # which skill was matched, e.g. "scaffold_dotnet_cqrs_service"
    skill_description: str
    questions: list[ClarificationQuestion]
    original_goal: str
    confidence: float = 0.0          # 0.0-1.0 match confidence


@dataclass
class ClarificationPending:
    """State stored per session while waiting for developer input."""
    session_id: str
    matched_skill: str
    original_goal: str
    questions: list[ClarificationQuestion]
    created_at: float = field(default_factory=time.time)
    answered: bool = False
    answers: dict = field(default_factory=dict)


# ─────────────────────────────────────────────────────────────────────────────
# Keyword → skill mapping — trained on skill names, descriptions, and tags
# ─────────────────────────────────────────────────────────────────────────────

# These keyword groups trigger direct skill matching without LLM overhead
_KEYWORD_SKILL_MAP: dict[str, str] = {
    # .NET / CQRS
    "dotnet":           "scaffold_dotnet_cqrs_service",
    ".net":             "scaffold_dotnet_cqrs_service",
    "cqrs":             "scaffold_dotnet_cqrs_service",
    "microservice":     "scaffold_dotnet_cqrs_service",
    "c# service":       "scaffold_dotnet_cqrs_service",
    "csharp":           "scaffold_dotnet_cqrs_service",
    "asp.net":          "scaffold_dotnet_cqrs_service",
    "webapi":           "scaffold_dotnet_cqrs_service",
    "api project":      "scaffold_dotnet_cqrs_service",

    # Full .NET app
    "dotnet app":       "generate_dotnet_app",
    ".net application": "generate_dotnet_app",
    "clean architecture": "generate_dotnet_app",

    # GitHub
    "pull request":     "github_list_prs",
    "pr review":        "github_post_pr_review",
    "create pr":        "github_create_pr",
    "github issue":     "github_create_issue",
    "code review":      "github_post_pr_review",

    # GitLab
    "gitlab pipeline":  "create_gitlab_pipeline",
    "ci pipeline":      "create_gitlab_pipeline",

    # Helm / K8s
    "helm chart":       "generate_helm_chart",
    "kubernetes":       "generate_k8s_manifests",
    "k8s":              "generate_k8s_manifests",

    # Keycloak
    "keycloak":         "keycloak_create_client",
    "oauth":            "keycloak_create_client",
    "sso":              "keycloak_create_client",

    # Testing
    "playwright":       "generate_playwright_tests",
    "e2e test":         "generate_playwright_tests",
    "integration test": "generate_playwright_tests",

    # General
    "web search":       "web_search",
    "search":           "web_search",
    "read file":        "read_file",
    "write file":       "write_file",
    "run python":       "execute_python",
    "summarise":        "summarise_text",
    "summarize":        "summarise_text",
}

# Placeholder examples that make the UI form helpful
_PARAM_PLACEHOLDERS: dict[str, str] = {
    "service_name":  "e.g. DangerousGoodsDeclaration",
    "namespace":     "e.g. AdPorts.Cargo.DGD",
    "output_dir":    "e.g. C:/Projects/DGD  or  /home/user/projects/dgd",
    "entities":      "e.g. Declaration, Consignment, Package",
    "database":      "postgres",
    "app_name":      "e.g. OrderService",
    "requirements":  "e.g. E-commerce order management with Products, Orders, Customers",
    "query":         "e.g. latest React 19 features",
    "path":          "e.g. C:/Projects/myfile.txt",
    "content":       "File content to write",
    "repo":          "e.g. owner/repo-name",
    "connector_id":  "e.g. github",
    "input":         "Text to process",
    "code":          "Python code snippet to execute",
}

_PARAM_DEFAULTS: dict[str, str] = {
    "database": "postgres",
    "entities": "Item",
}

_PARAM_SELECT_OPTIONS: dict[str, list[str]] = {
    "database": ["postgres", "sqlserver", "sqlite"],
}


# ─────────────────────────────────────────────────────────────────────────────
# In-memory pending sessions (Redis fallback available)
# ─────────────────────────────────────────────────────────────────────────────

_pending: dict[str, ClarificationPending] = {}


def _store_pending(session_id: str, pending: ClarificationPending):
    _pending[session_id] = pending
    # Evict sessions older than 30 minutes
    cutoff = time.time() - 1800
    stale = [k for k, v in _pending.items() if v.created_at < cutoff]
    for k in stale:
        del _pending[k]


def _get_pending(session_id: str) -> ClarificationPending | None:
    return _pending.get(session_id)


def _clear_pending(session_id: str):
    _pending.pop(session_id, None)


# ─────────────────────────────────────────────────────────────────────────────
# Core engine
# ─────────────────────────────────────────────────────────────────────────────

class ClarificationEngine:
    """
    Inspects a developer's goal, matches it to a skill, and collects
    missing parameters interactively before execution.
    """

    def check(
        self,
        goal: str,
        session_id: str | None = None,
    ) -> ClarificationNeeded | None:
        """
        Check if the goal needs clarification.

        Returns:
          ClarificationNeeded  — if required parameters are missing
          None                 — if goal is already complete / no skill matched
        """
        session_id = session_id or uuid.uuid4().hex

        skill_name, confidence = self._match_skill(goal)
        if not skill_name:
            return None

        skill = skill_registry.get(skill_name)
        if not skill:
            return None

        # Extract parameters already supplied in the goal text
        schema = skill.schema.get("input_schema", {})
        required_params = schema.get("required", [])
        properties = schema.get("properties", {})

        supplied = self._extract_supplied_params(goal, properties)
        missing = [p for p in required_params if p not in supplied]

        if not missing:
            # All required params already in the goal — no clarification needed
            return None

        # Build questions for missing required params
        questions = []
        for param_name in missing:
            prop = properties.get(param_name, {})
            questions.append(ClarificationQuestion(
                key=param_name,
                label=_humanize(param_name),
                description=prop.get("description", param_name),
                type=prop.get("type", "string") if param_name not in _PARAM_SELECT_OPTIONS else "select",
                required=True,
                options=_PARAM_SELECT_OPTIONS.get(param_name, []),
                placeholder=_PARAM_PLACEHOLDERS.get(param_name, ""),
                default=_PARAM_DEFAULTS.get(param_name, ""),
            ))

        # Also offer optional params with defaults as editable fields
        optional_params = [p for p in properties if p not in required_params and p not in supplied]
        for param_name in optional_params[:3]:   # cap at 3 optional fields
            prop = properties.get(param_name, {})
            default_val = str(prop.get("default", _PARAM_DEFAULTS.get(param_name, "")))
            questions.append(ClarificationQuestion(
                key=param_name,
                label=_humanize(param_name),
                description=prop.get("description", param_name),
                type=prop.get("type", "string") if param_name not in _PARAM_SELECT_OPTIONS else "select",
                required=False,
                options=_PARAM_SELECT_OPTIONS.get(param_name, []),
                placeholder=_PARAM_PLACEHOLDERS.get(param_name, ""),
                default=default_val,
            ))

        # Store pending state for this session
        pending = ClarificationPending(
            session_id=session_id,
            matched_skill=skill_name,
            original_goal=goal,
            questions=questions,
        )
        _store_pending(session_id, pending)

        return ClarificationNeeded(
            session_id=session_id,
            matched_skill=skill_name,
            skill_description=skill.description,
            questions=questions,
            original_goal=goal,
            confidence=confidence,
        )

    def resolve(self, session_id: str, answers: dict) -> str | None:
        """
        Receive developer answers and build an enriched goal string.

        Returns the enriched goal (ready to pass to orchestrator.run()),
        or None if no pending session found.
        """
        pending = _get_pending(session_id)
        if not pending:
            return None

        # Merge answers with defaults for unanswered optional fields
        params = {}
        for q in pending.questions:
            val = answers.get(q.key, "")
            if not val and q.default:
                val = q.default
            if val:
                params[q.key] = val

        _clear_pending(session_id)

        # Build enriched goal: original goal + "with params: key=value, ..."
        if params:
            param_str = ", ".join(f"{k}={v}" for k, v in params.items())
            return f"{pending.original_goal} [skill:{pending.matched_skill}] [params:{param_str}]"
        return pending.original_goal

    def get_pending(self, session_id: str) -> ClarificationPending | None:
        return _get_pending(session_id)

    def _match_skill(self, goal: str) -> tuple[str, float]:
        """
        Match a goal to a registered skill.
        Returns (skill_name, confidence) or ("", 0.0) if no match.

        Strategy (fast, no LLM):
          1. Exact keyword match from _KEYWORD_SKILL_MAP
          2. Fuzzy word overlap against skill names and descriptions
        """
        goal_lower = goal.lower()

        # Pass 1 — keyword map (highest confidence)
        for keyword, skill_name in _KEYWORD_SKILL_MAP.items():
            if keyword in goal_lower:
                if skill_registry.get(skill_name):
                    return skill_name, 0.9

        # Pass 2 — word overlap against registered skill names/descriptions
        goal_words = set(re.findall(r'\b\w{3,}\b', goal_lower))
        best_skill = ""
        best_score = 0.0

        for sname in skill_registry.list_skills():
            skill = skill_registry.get(sname)
            if not skill:
                continue
            target = f"{sname} {skill.description}".lower()
            target_words = set(re.findall(r'\b\w{3,}\b', target))
            overlap = len(goal_words & target_words)
            if overlap == 0:
                continue
            score = overlap / max(len(goal_words), 1)
            if score > best_score:
                best_score = score
                best_skill = sname

        # Only return a match if confidence is meaningful
        if best_score >= 0.25:
            return best_skill, best_score

        return "", 0.0

    def _extract_supplied_params(self, goal: str, properties: dict) -> dict:
        """
        Try to extract parameter values that the developer already named in the goal.
        e.g. "scaffold DangerousGoodsDeclaration namespace AdPorts.Cargo.DGD to C:/Projects"
        """
        supplied = {}
        goal_lower = goal.lower()

        # Check for explicit key=value or key: value patterns
        for param_name in properties:
            patterns = [
                rf'{param_name}\s*[=:]\s*([^\s,]+)',
                rf'{param_name.replace("_", " ")}\s*[=:]\s*([^\s,]+)',
            ]
            for pattern in patterns:
                m = re.search(pattern, goal_lower)
                if m:
                    supplied[param_name] = m.group(1)
                    break

        return supplied


def _humanize(snake: str) -> str:
    """Convert snake_case param name to 'Title Case Label'."""
    return snake.replace("_", " ").title()


# Singleton
clarification_engine = ClarificationEngine()
