"""
layer2_agents/specialists/legacy_migration_agent.py

LegacyMigrationAgent — Plans component-by-component modernization of existing systems.

Workflow:
  1. Analyse legacy system inventory (tech stack, coupling, data flows)
  2. Identify migration units (strangler-fig boundaries)
  3. Sequence migration order (dependency graph)
  4. Generate phased migration plan per component
  5. Traffic cutover strategy (blue-green / feature flags)
  6. Rollback plan per component
  7. Test strategy (parallel run + comparison)
"""
from __future__ import annotations
import json
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage


_MIGRATION_PLAN_PROMPT = """\
You are a Legacy System Migration Specialist at AD Ports Group.

Analyse the legacy system inventory below and produce a phased migration plan
using the Strangler Fig pattern.

Legacy System:
{legacy_description}

Target Architecture: {target_pattern}

Output a JSON object with this structure:
{{
  "migration_phases": [
    {{
      "phase": 1,
      "name": "phase name",
      "duration_weeks": 4,
      "components": ["list of components being migrated"],
      "strategy": "strangler-fig | big-bang | branch-by-abstraction",
      "cutover": "blue-green | feature-flag | canary",
      "risks": ["list of risks"],
      "rollback": "rollback procedure",
      "success_criteria": "how to verify success"
    }}
  ],
  "total_duration_weeks": 24,
  "recommended_team_size": 4,
  "key_dependencies": ["list of cross-cutting concerns to address first"],
  "data_migration_notes": "key data migration considerations"
}}

Output ONLY valid JSON.
"""


class LegacyMigrationAgent(AutonomousAgent):
    """Specialist agent for legacy system modernization planning."""

    AGENT_ID = "legacy-migration-specialist"

    SYSTEM_PROMPT = """\
You are the AD Ports Legacy System Migration Specialist.
You plan and oversee the modernization of legacy systems using:
- Strangler Fig pattern for incremental extraction
- Branch-by-abstraction for internal decoupling
- Blue-green deployment for zero-downtime cutovers
- Feature flags for gradual traffic migration

Always prioritize:
1. Zero data loss
2. No user-visible downtime during business hours
3. Parallel-run validation before decommission
4. Documented rollback per component
"""

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)
        self.llm = get_llm_provider()

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        ctx.input:
          - legacy_description: str  (description of current system)
          - target_pattern: str
          - components: list[str]
          - project_id: str
        """
        legacy_desc = ctx.input.get("legacy_description", "")
        target_pattern = ctx.input.get("target_pattern", "angular-mfe-dotnet-cqrs")
        components = ctx.input.get("components", [])

        if not legacy_desc and components:
            legacy_desc = f"Legacy system with components: {', '.join(components)}"

        plan = None
        try:
            prompt = _MIGRATION_PLAN_PROMPT.format(
                legacy_description=legacy_desc,
                target_pattern=target_pattern,
            )
            resp = await self.llm.complete(
                messages=[LLMMessage(role="user", content=prompt)],
                max_tokens=3000,
            )
            import re
            raw = resp.content.strip()
            match = re.search(r'\{[\s\S]*\}', raw)
            plan = json.loads(match.group()) if match else None
        except Exception as e:
            plan = {"error": f"Plan generation failed: {e}"}

        return {
            "agent": self.AGENT_ID,
            "target_pattern": target_pattern,
            "migration_plan": plan,
            "status": "completed",
            "best_practices": [
                "Start with a facade/anti-corruption layer in front of the legacy system",
                "Extract the lowest-coupling bounded context first to build team confidence",
                "Never migrate and refactor simultaneously — one at a time",
                "Keep the legacy system running in parallel for minimum 2 weeks after each extraction",
                "Data migration: use event replay / CQRS read-model approach where possible",
                "Gate each phase behind a feature flag in LaunchDarkly or Azure App Config",
                "Automate rollback: helm rollback + feature flag toggle = < 5 min MTTR",
            ],
        }


LEGACY_MIGRATION_DEFINITION = {
    "id": LegacyMigrationAgent.AGENT_ID,
    "name": "Legacy Migration Agent",
    "archetype": "autonomous",
    "icon": "🔄",
    "description": (
        "Plans component-by-component modernization of legacy systems using the Strangler Fig pattern. "
        "Generates phased migration plans with cutover strategies, rollback procedures, and parallel-run "
        "validation frameworks. Prioritizes zero data loss and zero downtime."
    ),
    "system_prompt": LegacyMigrationAgent.SYSTEM_PROMPT,
    "allowed_skills": ["jira_create_epic", "jira_create_story"],
    "tags": ["migration", "legacy", "modernization", "specialist"],
}
