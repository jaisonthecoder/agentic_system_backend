"""
layer2_agents/agent_store.py

AgentDefinition + AgentRegistry — the persistence layer for configured agents.

Architecture:
  AgentDefinition  → the data model stored in Postgres
  AgentRegistry    → singleton; in-memory dict bootstrapped from DB at startup
                     exposes instantiate(id) which returns a ready-to-run BaseAgent

The 4 archetypes map directly to the BaseAgent subclasses in base_agent.py:
  autonomous  → AutonomousAgent  (long-horizon, unattended)
  assistant   → AssistantAgent   (interactive, memory)
  pipeline    → PipelineAgent    (fixed DAG steps)
  event       → EventDrivenAgent (trigger-based)
"""
from __future__ import annotations
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─────────────────────────────────────────────────────────────────────────────
# AgentDefinition — the persisted config for one agent instance
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class AgentDefinition:
    id: str
    name: str
    archetype: str              # autonomous | assistant | pipeline | event
    icon: str = "🤖"
    description: str = ""
    system_prompt: str = "You are a helpful AI agent."
    allowed_skills: list[str] = field(default_factory=list)   # [] = all skills unrestricted
    max_iterations: int = 10
    max_cost_usd: float = 0.50
    tags: list[str] = field(default_factory=list)
    is_active: bool = True
    # Pipeline-specific: ordered steps with skill + args + dependencies
    pipeline_steps: list[dict] = field(default_factory=list)
    # Event-specific: list of event_type strings that wake this agent
    event_triggers: list[str] = field(default_factory=list)
    created_by: str = "system"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_api_dict(self) -> dict:
        """Dict safe for API responses — matches AgentsView card format."""
        archetype_display = {
            "autonomous": "Autonomous",
            "assistant":  "Assistant",
            "pipeline":   "Pipeline",
            "event":      "Event-driven",
        }
        return {
            "id":              self.id,
            "name":            self.name,
            "type":            archetype_display.get(self.archetype, self.archetype.capitalize()),
            "archetype":       self.archetype,
            "icon":            self.icon,
            "desc":            self.description,
            "description":     self.description,
            "system_prompt":   self.system_prompt,
            "allowed_skills":  self.allowed_skills,
            "max_iterations":  self.max_iterations,
            "max_cost_usd":    self.max_cost_usd,
            "tags":            self.tags,
            "is_active":       self.is_active,
            "pipeline_steps":  self.pipeline_steps,
            "event_triggers":  self.event_triggers,
            "created_by":      self.created_by,
            "created_at":      self.created_at,
            "updated_at":      self.updated_at,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Seed agents — replace the hardcoded AGENT_CATALOG in api.py
# These are inserted at first bootstrap if the agents table is empty.
# ─────────────────────────────────────────────────────────────────────────────

SEED_AGENTS: list[AgentDefinition] = [
    AgentDefinition(
        id="code-reviewer",
        name="Code Reviewer",
        archetype="autonomous",
        icon="🔍",
        description="Reviews PRs, analyses diffs, identifies bugs and security issues, posts review comments to GitHub.",
        system_prompt=(
            "You are a senior software engineer and security reviewer. "
            "When reviewing code, focus on: 1) Security vulnerabilities (injection, auth bypass, secrets in code), "
            "2) Logic errors and edge cases, 3) Performance issues, 4) Missing error handling. "
            "Always be specific — cite line numbers and explain the risk clearly. "
            "Use github_get_pr to fetch the PR, then github_post_review to post your findings."
        ),
        allowed_skills=["github_get_pr", "github_post_review", "web_search"],
        max_iterations=8,
        max_cost_usd=0.20,
        tags=["github", "security", "devops"],
    ),
    AgentDefinition(
        id="ticket-triager",
        name="Ticket Triager",
        archetype="autonomous",
        icon="🎫",
        description="Reads new Jira tickets, classifies severity, assigns to engineers, estimates effort.",
        system_prompt=(
            "You are a technical project manager. When triaging a Jira ticket: "
            "1) Fetch the ticket details, 2) Classify severity as Critical/High/Medium/Low based on user impact, "
            "3) Estimate story points (1/2/3/5/8/13), 4) Identify the right team/engineer based on the component. "
            "Be concise and decisive — every ticket needs a clear priority and owner."
        ),
        allowed_skills=["jira_get_ticket", "jira_create_ticket", "slack_send_message"],
        max_iterations=6,
        max_cost_usd=0.10,
        tags=["jira", "project-management"],
    ),
    AgentDefinition(
        id="report-builder",
        name="Report Builder",
        archetype="pipeline",
        icon="📊",
        description="Multi-step pipeline: fetch data → analyse → summarise → send report.",
        system_prompt="You are a data analyst. Produce clear, concise reports with actionable insights.",
        allowed_skills=["jira_get_ticket", "github_get_pr", "summarise_text", "slack_send_message"],
        max_iterations=5,
        max_cost_usd=0.15,
        tags=["reporting", "pipeline"],
        pipeline_steps=[
            {"name": "fetch_prs",      "skill": "github_get_pr",       "args": {"repo": "{input.repo}", "pr_number": 1},  "depends_on": []},
            {"name": "fetch_tickets",  "skill": "jira_get_ticket",     "args": {"key": "{input.ticket_key}"},              "depends_on": []},
            {"name": "summarise",      "skill": "summarise_text",      "args": {"text": "{steps.fetch_prs}"},              "depends_on": ["fetch_prs", "fetch_tickets"]},
            {"name": "notify",         "skill": "slack_send_message",  "args": {"channel": "engineering", "message": "{steps.summarise}"}, "depends_on": ["summarise"]},
        ],
    ),
    AgentDefinition(
        id="chat-assistant",
        name="Chat Assistant",
        archetype="assistant",
        icon="💬",
        description="Interactive Q&A with memory. Answers questions about your codebase, docs, and data.",
        system_prompt=(
            "You are a helpful engineering assistant with access to GitHub, Jira, and web search. "
            "Answer questions clearly and precisely. When you look something up, cite what you found. "
            "Maintain context across the conversation."
        ),
        allowed_skills=[],   # all skills — assistant needs full access
        max_iterations=10,
        max_cost_usd=0.50,
        tags=["chat", "assistant"],
    ),
    AgentDefinition(
        id="alert-responder",
        name="Alert Responder",
        archetype="event",
        icon="⚡",
        description="Wakes on system alerts, investigates, auto-remediates low-risk threats, escalates others.",
        system_prompt=(
            "You are an SRE on-call agent. When an alert fires: "
            "1) Understand the alert type and severity, "
            "2) Search for known remediation steps, "
            "3) Execute safe automated fixes (low risk only), "
            "4) Escalate with a clear incident summary if manual intervention is needed. "
            "Be fast, decisive, and conservative — do not take irreversible actions."
        ),
        allowed_skills=["web_search", "execute_python", "slack_send_message", "jira_create_ticket"],
        max_iterations=8,
        max_cost_usd=0.25,
        tags=["sre", "alerts", "event-driven"],
        event_triggers=["alert_fired", "deploy_done"],
    ),
    AgentDefinition(
        id="contract-analyst",
        name="Contract Analyst",
        archetype="autonomous",
        icon="⚖️",
        description="Reviews legal documents, extracts key clauses, flags risk terms, generates summaries.",
        system_prompt=(
            "You are a legal document analyst. When reviewing contracts: "
            "1) Extract indemnification clauses and unlimited liability terms, "
            "2) Flag unilateral modification rights and auto-renewal traps, "
            "3) Identify non-compete and IP assignment clauses, "
            "4) Note missing standard protections. "
            "For anything above $50k exposure, always recommend legal review. "
            "Be conservative — when in doubt, flag it."
        ),
        allowed_skills=["read_file", "summarise_text", "write_file"],
        max_iterations=6,
        max_cost_usd=0.20,
        tags=["legal", "documents"],
    ),
]

# ─────────────────────────────────────────────────────────────────────────────
# Phase 1-3: AI Portal Specialist Agent seeds
# ─────────────────────────────────────────────────────────────────────────────

from src.layer2_agents.specialists.backend_agent import BACKEND_AGENT_DEFINITION
from src.layer2_agents.specialists.devops_agent import DEVOPS_AGENT_DEFINITION
from src.layer2_agents.specialists.ba_story_agent import BA_STORY_AGENT_DEFINITION
from src.layer2_agents.specialists.pr_review_agent import PR_REVIEW_AGENT_DEFINITION
from src.layer2_agents.specialists.vulnerability_radar import VULNERABILITY_RADAR_DEFINITION
from src.layer2_agents.specialists.framework_migration_agent import FRAMEWORK_MIGRATION_DEFINITION
from src.layer2_agents.specialists.mpay_agent import MPAY_AGENT_DEFINITION
from src.layer2_agents.specialists.legacy_migration_agent import LEGACY_MIGRATION_DEFINITION

_SPECIALIST_DEFS = [
    BACKEND_AGENT_DEFINITION,
    DEVOPS_AGENT_DEFINITION,
    BA_STORY_AGENT_DEFINITION,
    PR_REVIEW_AGENT_DEFINITION,
    VULNERABILITY_RADAR_DEFINITION,
    FRAMEWORK_MIGRATION_DEFINITION,
    MPAY_AGENT_DEFINITION,
    LEGACY_MIGRATION_DEFINITION,
]

for _d in _SPECIALIST_DEFS:
    SEED_AGENTS.append(AgentDefinition(
        id=_d["id"],
        name=_d["name"],
        archetype=_d.get("archetype", "autonomous"),
        icon=_d.get("icon", "🤖"),
        description=_d.get("description", ""),
        system_prompt=_d.get("system_prompt", ""),
        allowed_skills=_d.get("allowed_skills", []),
        tags=_d.get("tags", []),
    ))

class AgentRegistry:
    """
    In-memory registry of all configured agents.
    Bootstrapped from Postgres on startup.
    Seed agents are inserted if the table is empty.
    """

    def __init__(self):
        self._agents: dict[str, AgentDefinition] = {}

    # ── Startup ───────────────────────────────────────────────────────────────

    async def bootstrap(self):
        """Load agents from Postgres. Insert seeds if table is empty."""
        from src.layer6_infrastructure.db import db
        if not db.available:
            # No DB — load seeds into memory only
            for a in SEED_AGENTS:
                self._agents[a.id] = a
            print(f"  [AgentRegistry] DB unavailable — {len(SEED_AGENTS)} seed agents loaded in-memory")
            return

        rows = await db.list_agents()
        if not rows:
            # First boot — insert seeds
            for a in SEED_AGENTS:
                await db.upsert_agent(a.to_dict())
                self._agents[a.id] = a
            print(f"  [AgentRegistry] Inserted {len(SEED_AGENTS)} seed agents into Postgres")
        else:
            for row in rows:
                defn = _row_to_defn(row)
                self._agents[defn.id] = defn
            print(f"  [AgentRegistry] {len(rows)} agent(s) loaded from Postgres")

    # ── CRUD ──────────────────────────────────────────────────────────────────

    def get(self, agent_id: str) -> AgentDefinition | None:
        return self._agents.get(agent_id)

    def list(self, include_inactive: bool = False) -> list[AgentDefinition]:
        agents = list(self._agents.values())
        if not include_inactive:
            agents = [a for a in agents if a.is_active]
        return agents

    async def create(self, data: dict) -> AgentDefinition:
        from src.layer6_infrastructure.db import db
        agent_id = data.get("id") or _slugify(data["name"])
        # Ensure unique id
        base = agent_id
        n = 1
        while agent_id in self._agents:
            agent_id = f"{base}-{n}"
            n += 1

        defn = AgentDefinition(
            id=agent_id,
            name=data["name"],
            archetype=data.get("archetype", "autonomous"),
            icon=data.get("icon", "🤖"),
            description=data.get("description", ""),
            system_prompt=data.get("system_prompt", "You are a helpful AI agent."),
            allowed_skills=data.get("allowed_skills", []),
            max_iterations=int(data.get("max_iterations", 10)),
            max_cost_usd=float(data.get("max_cost_usd", 0.50)),
            tags=data.get("tags", []),
            is_active=True,
            pipeline_steps=data.get("pipeline_steps", []),
            event_triggers=data.get("event_triggers", []),
            created_by=data.get("created_by", "ui-user"),
        )
        self._agents[defn.id] = defn
        await db.upsert_agent(defn.to_dict())
        print(f"  [AgentRegistry] Created agent '{defn.id}' ({defn.archetype})")
        return defn

    async def update(self, agent_id: str, data: dict) -> AgentDefinition:
        from src.layer6_infrastructure.db import db
        defn = self._agents.get(agent_id)
        if not defn:
            raise ValueError(f"Agent '{agent_id}' not found")
        updatable = ["name", "icon", "description", "system_prompt", "allowed_skills",
                     "max_iterations", "max_cost_usd", "tags", "is_active",
                     "pipeline_steps", "event_triggers"]
        for k in updatable:
            if k in data:
                setattr(defn, k, data[k])
        defn.updated_at = time.time()
        await db.upsert_agent(defn.to_dict())
        return defn

    async def delete(self, agent_id: str):
        """Soft-delete — sets is_active=False. Seed agents cannot be hard-deleted."""
        defn = self._agents.get(agent_id)
        if not defn:
            raise ValueError(f"Agent '{agent_id}' not found")
        defn.is_active = False
        defn.updated_at = time.time()
        from src.layer6_infrastructure.db import db
        await db.upsert_agent(defn.to_dict())

    # ── Instantiation ─────────────────────────────────────────────────────────

    def instantiate(self, agent_id: str):
        """
        Return a ready-to-run BaseAgent subclass configured with the stored definition.
        This is the bridge between AgentDefinition (data) and BaseAgent (execution).
        """
        from src.layer2_agents.base_agent import (
            AutonomousAgent, AssistantAgent, PipelineAgent,
            EventDrivenAgent, PipelineStep, EventTrigger,
        )
        defn = self._agents.get(agent_id)
        if not defn:
            raise ValueError(f"Agent '{agent_id}' not found in registry")
        if not defn.is_active:
            raise ValueError(f"Agent '{agent_id}' is inactive")

        if defn.archetype == "autonomous":
            return AutonomousAgent(agent_id=defn.id, defn=defn)
        elif defn.archetype == "assistant":
            return AssistantAgent(agent_id=defn.id, defn=defn)
        elif defn.archetype == "pipeline":
            steps = [
                PipelineStep(
                    name=s["name"],
                    skill_name=s.get("skill", "summarise_text"),
                    arguments_template=s.get("args", {}),
                    depends_on=s.get("depends_on", []),
                )
                for s in defn.pipeline_steps
            ]
            return PipelineAgent(agent_id=defn.id, steps=steps, defn=defn)
        elif defn.archetype == "event":
            triggers = [EventTrigger(t) for t in (defn.event_triggers or ["generic"])]
            return EventDrivenAgent(
                agent_id=defn.id,
                triggers=triggers,
                handler_prompt=defn.system_prompt,
                defn=defn,
            )
        else:
            return AutonomousAgent(agent_id=defn.id, defn=defn)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _row_to_defn(row: dict) -> AgentDefinition:
    return AgentDefinition(
        id=row["id"],
        name=row["name"],
        archetype=row.get("archetype", "autonomous"),
        icon=row.get("icon", "🤖"),
        description=row.get("description", ""),
        system_prompt=row.get("system_prompt", ""),
        allowed_skills=_jf(row.get("allowed_skills"), []),
        max_iterations=row.get("max_iterations", 10),
        max_cost_usd=row.get("max_cost_usd", 0.50),
        tags=_jf(row.get("tags"), []),
        is_active=row.get("is_active", True),
        pipeline_steps=_jf(row.get("pipeline_steps"), []),
        event_triggers=_jf(row.get("event_triggers"), []),
        created_by=row.get("created_by", "system"),
        created_at=row.get("created_at", time.time()),
        updated_at=row.get("updated_at", time.time()),
    )


def _jf(val, default):
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


def _slugify(name: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40]


# Singleton
agent_registry = AgentRegistry()
