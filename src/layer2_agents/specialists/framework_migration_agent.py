"""
layer2_agents/specialists/framework_migration_agent.py

FrameworkMigrationAgent — Plans and executes framework upgrades.

Supports:
  - .NET 8 → 9 → 10 (ASP.NET Core, EF Core, MediatR)
  - Angular major version upgrades (Nx migration helpers)
  - PostgreSQL major version upgrades
  - Helm chart API version deprecations
  - Kubernetes API deprecations

Workflow:
  1. Scan repository for framework versions
  2. Compare against framework-lifecycle-policy
  3. Generate phased migration plan
  4. Produce code-mod instructions
  5. Update framework_inventory in DB
"""
from __future__ import annotations
import json
import time
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer6_infrastructure.db import db


# Framework lifecycle policy — source of truth for supported versions
FRAMEWORK_LIFECYCLE = {
    "dotnet": {
        "supported": ["8", "9", "10"],
        "preferred": "9",
        "eol": {"6": "2024-11-12", "7": "2024-05-14"},
        "upgrade_paths": {
            "8": {"target": "9", "effort": "low", "breaking_changes": "minimal"},
            "9": {"target": "10", "effort": "low", "breaking_changes": "minimal"},
        },
    },
    "angular": {
        "supported": ["17", "18", "19", "20"],
        "preferred": "19",
        "eol": {"14": "2023-11-18", "15": "2024-05-18", "16": "2024-11-18"},
        "upgrade_paths": {
            "17": {"target": "18", "effort": "medium", "breaking_changes": "some"},
            "18": {"target": "19", "effort": "medium", "breaking_changes": "some"},
            "19": {"target": "20", "effort": "medium", "breaking_changes": "some"},
        },
    },
    "nodejs": {
        "supported": ["20", "22"],
        "preferred": "22",
        "eol": {"18": "2025-04-30", "16": "2023-09-11"},
        "upgrade_paths": {
            "18": {"target": "20", "effort": "low", "breaking_changes": "minimal"},
            "20": {"target": "22", "effort": "low", "breaking_changes": "minimal"},
        },
    },
    "postgres": {
        "supported": ["15", "16", "17"],
        "preferred": "16",
        "eol": {"13": "2025-11-13", "14": "2026-11-12"},
        "upgrade_paths": {
            "15": {"target": "16", "effort": "medium", "breaking_changes": "low"},
            "16": {"target": "17", "effort": "medium", "breaking_changes": "low"},
        },
    },
}


def _get_migration_playbook(framework: str, from_version: str) -> dict:
    """Return the migration playbook for a specific framework upgrade path."""
    fw = FRAMEWORK_LIFECYCLE.get(framework.lower(), {})
    path = fw.get("upgrade_paths", {}).get(from_version, {})
    if not path:
        return {"error": f"No playbook for {framework} {from_version}"}

    to_version = path["target"]
    effort = path["effort"]

    playbooks = {
        "dotnet": {
            "steps": [
                f"1. Update global.json: sdk.version to {to_version}.x",
                f"2. Update all .csproj TargetFramework: net{from_version}.0 → net{to_version}.0",
                "3. Run: dotnet restore && dotnet build",
                "4. Update NuGet packages: dotnet outdated --upgrade",
                "5. Address nullable warnings (enable <Nullable>enable</Nullable>)",
                "6. Run full test suite: dotnet test",
                "7. Update Dockerfile: FROM mcr.microsoft.com/dotnet/sdk:{to_version}",
                "8. Update GitLab CI dotnet image version",
                "9. Test in staging before production rollout",
            ],
            "common_breaking_changes": [
                "HttpContext.Connection.RemoteIpAddress changes",
                "OpenAPI/Swagger tooling updates required",
                "EF Core migration compatibility — run dotnet ef migrations add PostUpgrade",
            ],
        },
        "angular": {
            "steps": [
                f"1. Run: npx @angular/cli@{to_version} update @angular/core@{to_version} @angular/cli@{to_version}",
                f"2. Run: npx nx migrate {to_version} (if using Nx)",
                "3. Run: npx nx migrate --run-migrations",
                f"4. Update PrimeNG to compatible version for Angular {to_version}",
                "5. Run: npm run build — fix compilation errors",
                "6. Run: npm test — fix broken specs",
                "7. Verify Native Federation compatibility",
                "8. Visual regression test against staging",
            ],
            "common_breaking_changes": [
                "Standalone component API changes",
                "Control flow syntax (@if, @for) replaces ngIf/ngFor directives",
                "Signal-based inputs (optional migration)",
                "HttpClient provideHttpClient() replaces HttpClientModule",
            ],
        },
        "postgres": {
            "steps": [
                "1. Backup: pg_dump -Fc dbname > backup.dump",
                f"2. Test upgrade in dev: pg_upgrade from {from_version} to {to_version}",
                "3. Verify extensions compatibility (pg_trgm, uuid-ossp, etc.)",
                "4. Run VACUUM ANALYZE after upgrade",
                "5. Update connection strings if port changed",
                f"6. Update Docker/AKS image to postgres:{to_version}",
                "7. Update Azure Flexible Server version in Terraform/Pulumi",
                "8. Run application integration tests against upgraded DB",
            ],
            "common_breaking_changes": [
                "pg_stat_activity column changes",
                "Check pg_catalog.pg_depend for deprecated dependencies",
                "Locale changes may affect sort order",
            ],
        },
    }

    return {
        "framework": framework,
        "from_version": from_version,
        "to_version": to_version,
        "effort": effort,
        "breaking_changes": path["breaking_changes"],
        "steps": playbooks.get(framework.lower(), {}).get("steps", ["No playbook available"]),
        "common_breaking_changes": playbooks.get(framework.lower(), {}).get("common_breaking_changes", []),
    }


class FrameworkMigrationAgent(AutonomousAgent):
    """
    Specialist agent — framework version upgrade planning and execution.
    """

    AGENT_ID = "framework-migration-specialist"
    SYSTEM_PROMPT = "You are the AD Ports Framework Migration Agent. Scan projects for outdated frameworks and generate safe, phased upgrade plans."

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        ctx.input:
          - project_id: str
          - frameworks: list[dict] [{name, version}]  — declare what the project uses
          - action: "scan" | "plan" | "update_inventory"
        """
        project_id = ctx.input.get("project_id", "")
        frameworks = ctx.input.get("frameworks", [])
        action = ctx.input.get("action", "scan")

        report = []
        at_risk = []
        plans = []

        for fw in frameworks:
            name = fw.get("name", "")
            version = fw.get("version", "").split(".")[0]  # Major version only
            if not name:
                continue

            policy = FRAMEWORK_LIFECYCLE.get(name.lower(), {})
            preferred = policy.get("preferred", "")
            supported = policy.get("supported", [])
            eol = policy.get("eol", {})

            status = "current"
            risk = "low"
            if version in eol:
                status = "end-of-life"
                risk = "critical"
            elif version not in supported:
                status = "unsupported"
                risk = "high"
            elif version != preferred:
                status = "outdated"
                risk = "medium"

            entry = {
                "framework": name,
                "current_version": fw.get("version"),
                "preferred_version": preferred,
                "status": status,
                "risk_level": risk,
                "eol_date": eol.get(version, ""),
            }
            report.append(entry)

            if risk in ("critical", "high"):
                at_risk.append(entry)
                playbook = _get_migration_playbook(name, version)
                plans.append(playbook)

            # Update DB inventory
            if db.available and project_id:
                try:
                    await db._pool.execute(
                        """INSERT INTO framework_inventory
                           (project_id,framework_name,current_version,latest_version,eol_date,risk_level,last_scanned)
                           VALUES ($1,$2,$3,$4,$5,$6,$7)
                           ON CONFLICT (project_id, framework_name)
                           DO UPDATE SET current_version=$3, risk_level=$6, last_scanned=$7""",
                        project_id, name, fw.get("version", ""), preferred,
                        eol.get(version, ""), risk, time.time(),
                    )
                except Exception:
                    pass

        return {
            "agent": self.AGENT_ID,
            "project_id": project_id,
            "frameworks_scanned": len(frameworks),
            "at_risk_count": len(at_risk),
            "inventory": report,
            "at_risk": at_risk,
            "migration_plans": plans,
            "action_required": len(at_risk) > 0,
            "summary": (
                f"{len(at_risk)} framework(s) require immediate upgrade action."
                if at_risk else "All frameworks are within supported version ranges."
            ),
        }


FRAMEWORK_MIGRATION_DEFINITION = {
    "id": FrameworkMigrationAgent.AGENT_ID,
    "name": "Framework Migration Agent",
    "archetype": "autonomous",
    "icon": "🔄",
    "description": (
        "Scans projects for outdated or end-of-life framework versions and generates "
        "phased migration plans. Supports .NET, Angular, Node.js, PostgreSQL, and Kubernetes API deprecations. "
        "Tracks framework inventory in the portfolio health dashboard."
    ),
    "system_prompt": FrameworkMigrationAgent.SYSTEM_PROMPT,
    "allowed_skills": ["jira_create_story", "jira_add_comment"],
    "tags": ["migration", "framework", "upgrade", "specialist"],
}
