# Auto-import all skill packages so @skill decorators register on startup
from src.layer3_skills import builtin_skills, custom_skills, dotnet_skills, mcp_skills

# Phase 1-3: AD Ports specialist skill packages
from src.layer3_skills.adports import (
    dotnet_cqrs_adports_skills,
    gitlab_ci_skills,
    keycloak_skills,
    playwright_skills,
    helm_k8s_skills,
)

# AD Ports MCP tool skills (GitLab, Jira)
from src.layer0_interface.mcp_servers import gitlab_mcp, jira_mcp

# Sync registered SkillGroups → SkillPackRegistry (so all groups are installable as packs)
from src.layer3_skills.adports import _register_adports_packs
_register_adports_packs()
