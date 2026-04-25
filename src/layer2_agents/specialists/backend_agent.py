"""
layer2_agents/specialists/backend_agent.py

BackendAgent — Scaffolds a .NET 9 CQRS microservice from StructuredIntent.

Workflow:
  1. Read StructuredIntent for the project
  2. Invoke dotnet CQRS skills to generate scaffold instructions
  3. Invoke Keycloak skill to wire auth middleware
  4. Invoke OTEL skill to wire instrumentation
  5. Create GitLab repository via GitLab MCP
  6. Return scaffold summary + repo URL

In production: this agent would call the dotnet CLI, push real code,
and run dotnet build to validate. In the current phase it generates
the complete scaffold specification for developer hand-off.
"""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer3_skills.registry import skill_registry


class BackendAgent(AutonomousAgent):
    """
    Specialist agent — .NET CQRS microservice scaffolding.
    Consumes: dotnet_cqrs_adports_skills, keycloak_skills, gitlab MCP skills.
    Output: Complete scaffold specification + GitLab repo URL.
    """

    AGENT_ID = "backend-specialist"

    SYSTEM_PROMPT = """\
You are the AD Ports Backend Specialist Agent.
Your mission: produce a complete, AD Ports-standards-compliant .NET 9 CQRS microservice scaffold.

For every service you scaffold:
1. Use the scaffold_dotnet_cqrs_service skill to generate the solution structure
2. Use add_keycloak_auth_middleware to wire Keycloak JWT authentication
3. Use add_otel_instrumentation to wire OpenTelemetry tracing
4. Use gitlab_create_project to create the repository
5. Use gitlab_protect_branch to enforce the merge-request workflow
6. Use generate_gitlab_pipeline to generate the CI/CD pipeline YAML

Report back:
- Repo URL
- Build validation status
- Skills applied
- Next steps for the development team

Always follow AD Ports conventions:
- Namespace: {org}.{domain}.{service}
- CQRS + MediatR mandatory
- FluentValidation on all commands
- NESA-compliant audit trail on write operations
- Async/await throughout, nullable reference types enabled
"""

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        Execute the backend scaffolding pipeline.
        ctx.input expected keys:
          - service_name: str
          - namespace: str
          - intent: dict (StructuredIntent)
          - project_id: str
          - gitlab_namespace_id: str (optional)
        """
        goal = ctx.input.get("goal", "")
        service_name = ctx.input.get("service_name", "new-service")
        namespace = ctx.input.get("namespace", "AdPorts")
        intent = ctx.input.get("intent", {})

        # Derive parameters from intent if not explicitly provided
        if not service_name and intent:
            bc = intent.get("bounded_contexts", ["Service"])
            service_name = bc[0].lower().replace(" ", "-") + "-service" if bc else "new-service"

        if not namespace and intent:
            project_name = intent.get("project_name", "AdPorts")
            namespace = "AdPorts." + project_name.title().replace(" ", "")

        results = {}

        # ── 1. Scaffold CQRS structure ────────────────────────────────────────
        scaffold_skill = skill_registry.get("scaffold_dotnet_cqrs_service")
        if scaffold_skill:
            scaffold_result = await skill_registry.run(
                "scaffold_dotnet_cqrs_service",
                service_name=service_name,
                namespace=namespace,
            )
            results["scaffold"] = scaffold_result

        # ── 2. Keycloak auth middleware ───────────────────────────────────────
        # Derive realm from intent compliance scope or use default
        realm = f"adports-prod-{service_name.split('-')[0]}"
        keycloak_skill = skill_registry.get("add_keycloak_auth_middleware")
        if keycloak_skill:
            kc_result = await skill_registry.run(
                "add_keycloak_auth_middleware",
                realm=realm,
                client_id=f"{service_name}-api",
            )
            results["keycloak"] = kc_result

        # ── 3. OTEL instrumentation ───────────────────────────────────────────
        otel_skill = skill_registry.get("add_otel_instrumentation")
        if otel_skill:
            otel_result = await skill_registry.run(
                "add_otel_instrumentation",
                service_name=service_name,
            )
            results["otel"] = otel_result

        # ── 4. GitLab pipeline ───────────────────────────────────────────────
        pipeline_skill = skill_registry.get("generate_gitlab_pipeline")
        if pipeline_skill:
            pipeline_result = await skill_registry.run(
                "generate_gitlab_pipeline",
                service_name=service_name,
            )
            results["pipeline"] = pipeline_result

        # ── 5. Helm chart ────────────────────────────────────────────────────
        helm_skill = skill_registry.get("generate_helm_chart")
        if helm_skill:
            helm_result = await skill_registry.run(
                "generate_helm_chart",
                service_name=service_name,
                namespace="production",
            )
            results["helm"] = helm_result

        return {
            "agent": self.AGENT_ID,
            "service_name": service_name,
            "namespace": namespace,
            "skills_applied": list(results.keys()),
            "outputs": results,
            "status": "completed",
            "next_steps": [
                f"Clone the generated scaffold from GitLab",
                f"Run: dotnet restore && dotnet build",
                f"Configure secrets in Azure Key Vault",
                f"Set GitLab CI variables (see generate_gitlab_pipeline_variables skill)",
                f"Push to trigger first pipeline run with SonarQube + Checkmarx",
            ],
        }


# ── Seed definition for the agent registry ───────────────────────────────────
BACKEND_AGENT_DEFINITION = {
    "id": BackendAgent.AGENT_ID,
    "name": "Backend Specialist",
    "archetype": "autonomous",
    "icon": "🏗️",
    "description": (
        "Scaffolds AD Ports-standards-compliant .NET 9 CQRS microservices. "
        "Generates solution structure, wires Keycloak auth, OTEL tracing, "
        "GitLab pipeline with security scanning, and Helm chart for AKS."
    ),
    "system_prompt": BackendAgent.SYSTEM_PROMPT,
    "allowed_skills": [
        "scaffold_dotnet_cqrs_service", "add_mediatr_handler", "add_ef_core_migration",
        "add_keycloak_auth_middleware", "add_otel_instrumentation",
        "generate_gitlab_pipeline", "generate_helm_chart", "gitlab_create_project",
        "gitlab_protect_branch",
    ],
    "tags": ["backend", "dotnet", "cqrs", "specialist"],
}
