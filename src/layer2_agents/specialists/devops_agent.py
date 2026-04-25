"""
layer2_agents/specialists/devops_agent.py

DevOpsAgent — Generates CI/CD pipelines with security scanning baked in.
Works alongside BackendAgent (waits for repo URL) and SecurityAgent.

Output: GitLab pipeline YAML committed to repo + pipeline run URL.
"""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer3_skills.registry import skill_registry


class DevOpsAgent(AutonomousAgent):
    """
    Specialist agent — GitLab CI/CD pipeline generation.
    Waits for BackendAgent to produce repo URL before running.
    """

    AGENT_ID = "devops-specialist"

    SYSTEM_PROMPT = """\
You are the AD Ports DevOps Specialist Agent.
Your mission: generate a complete, secure CI/CD pipeline for every service.

Every pipeline MUST include:
  1. Build stage — dotnet restore + build
  2. Unit test stage — with coverage reporting
  3. SonarQube SAST — quality gate blocks merge on failure
  4. Checkmarx SAST — High/Critical findings block merge
  5. Snyk SCA — high severity CVEs block merge
  6. Container build — Docker multi-stage
  7. Trivy scan — Critical CVEs block push to ACR
  8. Helm deploy to staging — with --wait
  9. Playwright E2E against staging
  10. Manual gate for production deploy

AD Ports pipeline template repository: adports/adports-pipelines
All new pipelines must extend from that template so security fixes propagate.

Report: pipeline YAML + variable list + first run URL.
"""

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        ctx.input expected keys:
          - service_name: str
          - repo_url: str (from BackendAgent)
          - project_id: str
          - compliance_scope: list[str]
        """
        service_name = ctx.input.get("service_name", "service")
        repo_url = ctx.input.get("repo_url", "")
        compliance_scope = ctx.input.get("compliance_scope", [])
        results = {}

        # ── Generate pipeline YAML ────────────────────────────────────────────
        pipeline_skill = skill_registry.get("generate_gitlab_pipeline")
        if pipeline_skill:
            results["pipeline_yaml"] = await skill_registry.run(
                "generate_gitlab_pipeline",
                service_name=service_name,
            )

        # ── Generate variable list ────────────────────────────────────────────
        vars_skill = skill_registry.get("generate_gitlab_pipeline_variables")
        if vars_skill:
            results["required_variables"] = await skill_registry.run(
                "generate_gitlab_pipeline_variables",
                service_name=service_name,
            )

        # ── Generate SonarQube quality gate recommendation ────────────────────
        sonar_note = (
            "SonarQube Quality Gate: AD_Ports_Standard\n"
            "  - Coverage ≥ 80%\n"
            "  - 0 Critical/Blocker code smells\n"
            "  - Duplication < 3%\n"
            "  - Security hotspot review: 100%\n"
        )
        if "NESA" in compliance_scope:
            sonar_note += "  - NESA: Additional security rules active\n"
        results["sonarqube"] = sonar_note

        # ── Checkmarx preset recommendation ──────────────────────────────────
        results["checkmarx"] = (
            f"Checkmarx Preset: AD_Ports_WebApp\n"
            f"  Service: {service_name}\n"
            f"  Team: /AD_Ports\n"
            f"  Scan on: merge to main + feature branches\n"
            f"  Block threshold: High, Critical\n"
            f"  Auto-ticket: Medium, Low → Jira with label 'security'\n"
        )

        return {
            "agent": self.AGENT_ID,
            "service_name": service_name,
            "repo_url": repo_url,
            "outputs": results,
            "status": "completed",
            "next_steps": [
                "Commit .gitlab-ci.yml to the repository root",
                "Set required CI variables in GitLab project settings",
                "Configure SonarQube project with the AD_Ports_Standard quality gate",
                "Set Checkmarx project team to /AD_Ports",
                "First pipeline run triggers automatically on commit to main",
            ],
        }


DEVOPS_AGENT_DEFINITION = {
    "id": DevOpsAgent.AGENT_ID,
    "name": "DevOps Specialist",
    "archetype": "autonomous",
    "icon": "🚀",
    "description": (
        "Generates GitLab CI/CD pipelines with security scanning baked in from day one. "
        "Covers: build, unit tests, SonarQube, Checkmarx, Snyk, Trivy, Helm deploy, "
        "Playwright E2E, and production manual gate."
    ),
    "system_prompt": DevOpsAgent.SYSTEM_PROMPT,
    "allowed_skills": [
        "generate_gitlab_pipeline", "generate_gitlab_pipeline_variables",
        "gitlab_create_project", "gitlab_protect_branch", "gitlab_trigger_pipeline",
        "gitlab_set_project_variable",
    ],
    "tags": ["devops", "gitlab", "cicd", "security", "specialist"],
}
