"""
layer3_skills/skill_pack.py

Skill Pack Distribution System
================================
Converts registered AgentOS skills into IDE-native instruction files and
delivers them to any developer's local project — regardless of where the
backend is hosted (local or remote).

WHAT IS A SKILL PACK?
  A named, curated bundle of related skills from the central platform.
  Example: "dotnet-cqrs" bundles scaffold_dotnet_cqrs_service + related skills.
  Example: "hr-module" bundles all HR-related skills.
  Example: "devops" bundles Helm, GitLab CI, Keycloak, Playwright skills.

HOW DO FILES GET TO THE DEVELOPER'S MACHINE?
  Three delivery methods (all produce the same IDE files):

  1. MCP tool — install_skill_pack
     IDE's AI assistant calls the tool → server returns {files: [{path, content}]}
     IDE AI then creates each file in the workspace.
     Works because VS Code Copilot Agent / Cursor AI / Windsurf AI can write
     files to the project when given file content by a tool.

  2. ZIP download
     GET /api/v1/store/skill-packs/{name}/download
     Developer downloads and extracts to project root.
     Works for any IDE without MCP.

  3. JSON manifest
     GET /api/v1/store/skill-packs/{name}/manifest
     Returns {files: [{path, content}]} — developer uses it programmatically.

IDE-SPECIFIC DIRECTORIES CREATED:
  IDE                 | Directory               | File type
  --------------------|-------------------------|---------------------------
  VS Code (Copilot)   | .github/skills/<name>/  | SKILL.md
  VS Code (Copilot)   | .github/instructions/   | <name>.instructions.md
  Cursor              | .cursor/rules/          | <name>.mdc
  Windsurf            | .windsurf/rules/        | <name>.md
  Codex (OpenAI)      | .codex/                 | <name>.md
  Claude (Anthropic)  | .claude/skills/<name>/  | SKILL.md
  AGENTS.md           | . (root)                | AGENTS.md (appended)
"""
from __future__ import annotations

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer3_skills.registry import skill_registry, skill_group_registry


# ─────────────────────────────────────────────────────────────────────────────
# IDE format descriptors
# ─────────────────────────────────────────────────────────────────────────────

# All IDE targets we generate files for
IDE_TARGETS = [
    "vscode",      # VS Code + GitHub Copilot
    "cursor",      # Cursor
    "windsurf",    # Windsurf
    "codex",       # OpenAI Codex
    "claude",      # Claude / Anthropic
]


# ─────────────────────────────────────────────────────────────────────────────
# SkillPack — a named, curated bundle
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SkillPack:
    """
    A curated bundle of related skills that can be installed into any IDE.
    """
    id: str                               # e.g. "dotnet-cqrs", "hr-module"
    label: str                            # e.g. "AD Ports .NET CQRS Scaffold"
    description: str
    icon: str = "📦"
    category: str = "developer-tools"
    tags: list[str] = field(default_factory=list)
    skill_names: list[str] = field(default_factory=list)   # explicit list
    auto_tags: list[str] = field(default_factory=list)     # dynamic: all skills with these tags
    version: str = "1.0.0"
    author: str = "AgentOS Platform"

    def resolve_skills(self) -> list:
        """
        Resolve actual SkillDefinition objects from both explicit names and auto-tags.
        Excludes internal sub-skills (status='internal').
        """
        from src.layer3_skills.registry import skill_registry
        found: dict[str, Any] = {}

        # Explicit names
        for name in self.skill_names:
            sk = skill_registry.get(name)
            if sk and sk.status != "internal":
                found[name] = sk

        # Auto-tag discovery
        if self.auto_tags:
            for name in skill_registry.list_skills():
                sk = skill_registry.get(name)
                if not sk or sk.status == "internal":
                    continue
                skill_tags = set(getattr(sk, "tags", []) or [])
                skill_cat  = getattr(sk, "category", "")
                if skill_tags & set(self.auto_tags) or skill_cat in self.auto_tags:
                    found[name] = sk

        return list(found.values())


# ─────────────────────────────────────────────────────────────────────────────
# Pre-defined skill packs (auto-populated from registered groups + tags)
# ─────────────────────────────────────────────────────────────────────────────

_BUILTIN_PACKS: list[SkillPack] = [
    SkillPack(
        id="dotnet-cqrs",
        label="AD Ports .NET CQRS",
        description=(
            "Complete toolkit for scaffolding production-ready .NET 9 CQRS microservices "
            "following AD Ports architecture standards. Includes Clean Architecture scaffold, "
            "MediatR CQRS, EF Core, Keycloak JWT, xUnit tests, Dockerfile, GitLab CI."
        ),
        icon="🏗️",
        category="developer-tools",
        tags=["dotnet", "cqrs", "csharp", "microservice"],
        skill_names=[
            "scaffold_dotnet_cqrs_service",
            "generate_dotnet_app",
        ],
    ),
    SkillPack(
        id="github",
        label="GitHub Integration",
        description=(
            "Full GitHub skill set: list/create PRs, post review comments, create issues, "
            "manage branches, search code, get workflow runs. Requires a GitHub PAT connector."
        ),
        icon="🐙",
        category="developer-tools",
        tags=["github", "pr", "code-review", "devops"],
        skill_names=[
            "github_list_prs", "github_create_pr", "github_get_pr_detail",
            "github_get_pr_diff", "github_post_pr_review", "github_add_review_comment",
            "github_merge_pr", "github_create_issue", "github_create_branch",
            "github_get_file_content", "github_get_file", "github_list_files",
            "github_search_code", "github_get_workflow_runs",
            # legacy names also accepted
            "github_get_pr", "github_post_review",
        ],
    ),
    SkillPack(
        id="gitlab-ci",
        label="GitLab CI/CD",
        description=(
            "GitLab pipeline management: create, trigger, and monitor pipelines. "
            "Generate GitLab CI YAML for any project type."
        ),
        icon="🦊",
        category="devops",
        tags=["gitlab", "ci", "cd", "pipeline"],
        skill_names=[
            "generate_gitlab_pipeline", "generate_gitlab_pipeline_variables",
            "gitlab_create_merge_request", "gitlab_create_project",
            "gitlab_get_pipeline_status", "gitlab_protect_branch",
            "gitlab_set_project_variable", "gitlab_trigger_pipeline",
        ],
    ),
    SkillPack(
        id="keycloak",
        label="Keycloak IAM",
        description=(
            "Keycloak Identity and Access Management skills: create clients, assign roles, "
            "setup realms, configure OAuth2/OIDC flows. AD Ports SSO standard."
        ),
        icon="🔐",
        category="security",
        tags=["keycloak", "oauth", "iam", "sso", "security"],
        skill_names=[
            "create_keycloak_realm",
            "add_keycloak_client",
            "configure_realm_roles_and_groups",
        ],
    ),
    SkillPack(
        id="helm-k8s",
        label="Helm & Kubernetes",
        description=(
            "Kubernetes infrastructure skills: generate Helm charts, K8s manifests, "
            "deploy services, manage namespaces. AD Ports cloud-native standard."
        ),
        icon="⛵",
        category="infrastructure",
        tags=["helm", "kubernetes", "k8s", "cloud"],
        skill_names=[
            "generate_helm_chart",
            "generate_hpa_config",
            "generate_kong_ingress",
        ],
    ),
    SkillPack(
        id="playwright",
        label="Playwright E2E Testing",
        description=(
            "End-to-end testing skills using Playwright. Generate test suites, "
            "run tests, capture screenshots. Supports TypeScript and C# targets."
        ),
        icon="🎭",
        category="testing",
        tags=["playwright", "e2e", "testing", "frontend"],
        skill_names=[
            "scaffold_playwright_project",
            "generate_page_object",
            "generate_api_contract_tests",
            "generate_k6_load_test",
        ],
    ),
    SkillPack(
        id="jira",
        label="Jira Project Management",
        description=(
            "Jira integration skills: create epics, stories, tickets, add comments, "
            "list and transition tickets. Integrates with AD Ports Jira instance."
        ),
        icon="🎫",
        category="productivity",
        tags=["jira", "project-management", "agile"],
        skill_names=[
            "jira_create_epic", "jira_create_story", "jira_create_ticket",
            "jira_get_ticket", "jira_list_tickets", "jira_add_comment",
            "jira_transition_ticket",
        ],
    ),
    SkillPack(
        id="devops-full",
        label="Full DevOps Toolkit",
        description=(
            "Complete DevOps skill bundle: GitHub, GitLab CI, Helm/K8s, Keycloak, Playwright. "
            "Everything a team needs for a full CI/CD + IAM + testing workflow."
        ),
        icon="🚀",
        category="devops",
        tags=["devops", "ci", "cd", "infrastructure", "security", "testing"],
        skill_names=[
            # GitHub
            "github_list_prs", "github_create_pr", "github_post_pr_review",
            "github_create_issue", "github_create_branch", "github_search_code",
            # GitLab
            "generate_gitlab_pipeline", "gitlab_trigger_pipeline", "gitlab_get_pipeline_status",
            "gitlab_create_merge_request",
            # Helm/K8s
            "generate_helm_chart", "generate_hpa_config", "generate_kong_ingress",
            # Keycloak
            "create_keycloak_realm", "add_keycloak_client",
            # Playwright
            "scaffold_playwright_project", "generate_page_object",
        ],
    ),
    SkillPack(
        id="builtin",
        label="Core Platform Skills",
        description=(
            "Built-in utility skills: file read/write, web search, Python execution, "
            "text summarisation. Available in every project automatically."
        ),
        icon="⚙️",
        category="builtin",
        tags=["builtin", "utility", "core"],
        skill_names=["read_file", "write_file", "web_search", "execute_python", "summarise_text"],
    ),
]


class SkillPackRegistry:
    """
    Registry of available skill packs.
    Combines pre-defined builtin packs with dynamically discovered packs
    from registered SkillGroups.
    """

    def __init__(self):
        self._packs: dict[str, SkillPack] = {p.id: p for p in _BUILTIN_PACKS}

    def register(self, pack: SkillPack):
        self._packs[pack.id] = pack

    def get(self, pack_id: str) -> SkillPack | None:
        # Direct lookup
        if pack_id in self._packs:
            return self._packs[pack_id]
        # Try to auto-create a pack from a tag or category name
        return self._auto_create(pack_id)

    def list_packs(self) -> list[dict]:
        """Return all packs as serializable dicts, enriched with live skill counts."""
        result = []
        for pack in self._packs.values():
            skills = pack.resolve_skills()
            result.append({
                "id":          pack.id,
                "label":       pack.label,
                "description": pack.description,
                "icon":        pack.icon,
                "category":    pack.category,
                "tags":        pack.tags,
                "skill_count": len(skills),
                "skills":      [s.name for s in skills],
                "version":     pack.version,
                "author":      pack.author,
            })
        return result

    def _auto_create(self, tag: str) -> SkillPack | None:
        """Dynamically create a pack for any tag by scanning the registry."""
        skills_with_tag = []
        for name in skill_registry.list_skills():
            sk = skill_registry.get(name)
            if not sk or sk.status == "internal":
                continue
            skill_tags = set(getattr(sk, "tags", []) or [])
            if tag.lower() in skill_tags or tag.lower() == getattr(sk, "category", ""):
                skills_with_tag.append(name)

        if not skills_with_tag:
            return None

        return SkillPack(
            id=tag,
            label=f"{tag.replace('-', ' ').title()} Skills",
            description=f"All AgentOS skills tagged with '{tag}'.",
            icon="📦",
            tags=[tag],
            skill_names=skills_with_tag,
        )


skill_pack_registry = SkillPackRegistry()


# ─────────────────────────────────────────────────────────────────────────────
# IDE File Converter — the heart of the system
# ─────────────────────────────────────────────────────────────────────────────

class IDESkillInstaller:
    """
    Converts AgentOS SkillDefinitions into IDE-native instruction files
    for every major AI coding assistant.

    Output: dict[relative_path → file_content]
    The same dict is used for:
      - ZIP download (bytes)
      - MCP tool response (JSON)
      - Direct write (if local)
    """

    def build_file_tree(
        self,
        pack: SkillPack,
        ide_targets: list[str] | None = None,
    ) -> dict[str, str]:
        """
        Build the complete file tree for a skill pack across all (or selected) IDEs.

        Returns: {relative_path: content}
        e.g. {
          ".github/skills/scaffold-dotnet-cqrs/SKILL.md": "---\\nname: ...",
          ".cursor/rules/scaffold-dotnet-cqrs.mdc": "---\\ndescription: ...",
          ...
        }
        """
        targets = ide_targets or IDE_TARGETS
        skills = pack.resolve_skills()

        if not skills:
            return {}

        files: dict[str, str] = {}

        for skill_def in skills:
            slug = _slugify(skill_def.name)

            if "vscode" in targets:
                files.update(self._vscode_skill(skill_def, slug))

            if "cursor" in targets:
                files.update(self._cursor_rule(skill_def, slug))

            if "windsurf" in targets:
                files.update(self._windsurf_rule(skill_def, slug))

            if "codex" in targets:
                files.update(self._codex_instruction(skill_def, slug))

            if "claude" in targets:
                files.update(self._claude_skill(skill_def, slug))

        # Top-level AGENTS.md (works for Codex, Claude, Cursor, VS Code)
        if targets:
            files[".github/instructions/agentos.instructions.md"] = (
                self._workspace_instructions(pack, skills)
            )

        # Pack index README
        files[".agentos/skill-packs/README.md"] = self._pack_readme(pack, skills)

        return files

    # ── VS Code / GitHub Copilot ──────────────────────────────────────────────

    def _vscode_skill(self, sk, slug: str) -> dict[str, str]:
        """
        Creates a SKILL.md under .github/skills/<slug>/
        VS Code Copilot Agent loads this when the skill is relevant.
        """
        params = sk.schema.get("input_schema", {}).get("properties", {})
        required = set(sk.schema.get("input_schema", {}).get("required", []))

        param_lines = "\n".join(
            f"- `{k}` ({'required' if k in required else 'optional'}): "
            f"{v.get('description', k)}"
            for k, v in params.items()
        )

        # Truncate description for frontmatter (YAML value limit)
        short_desc = sk.description[:200].replace("'", "\"")

        content = f"""---
name: {slug}
description: 'AgentOS skill — {short_desc}'
argument-hint: '{" ".join(params.keys())}'
user-invocable: true
---

# {sk.name.replace("_", " ").title()}

**Source:** AgentOS Platform  |  **Category:** {getattr(sk, "category", "custom")}

## What This Skill Does
{sk.description}

## Parameters
{param_lines if param_lines else "No parameters required."}

## How to Use (VS Code + Copilot)
This skill is available as an MCP tool via the AgentOS MCP server.

### Option 1 — Chat Prompt
Ask GitHub Copilot:
```
Use the {sk.name} skill with [your parameters]
```

### Option 2 — Direct MCP Call
The AgentOS MCP server exposes this as tool `{sk.name}`.
Configure via `.vscode/mcp.json`:
```json
{{
  "servers": {{
    "agentos": {{
      "type": "sse",
      "url": "https://your-agentos-server/mcp/sse"
    }}
  }}
}}
```

## Tags
{", ".join(getattr(sk, "tags", []) or [])}
"""
        return {f".github/skills/{slug}/SKILL.md": content}

    # ── Cursor ────────────────────────────────────────────────────────────────

    def _cursor_rule(self, sk, slug: str) -> dict[str, str]:
        """
        Creates a .mdc rule file under .cursor/rules/
        Cursor's AI reads these when the description matches the task.
        """
        params = sk.schema.get("input_schema", {}).get("properties", {})
        required = set(sk.schema.get("input_schema", {}).get("required", []))
        short_desc = sk.description[:300].replace("'", "\"")

        param_table = "\n".join(
            f"| `{k}` | {'Yes' if k in required else 'No'} | {v.get('description', k)} |"
            for k, v in params.items()
        )

        content = f"""---
description: >-
  AgentOS: {sk.description[:120]}
  Use when: {_use_when_hint(sk)}
globs: []
alwaysApply: false
---

# AgentOS Skill: {sk.name.replace("_", " ").title()}

> **Platform skill** from AgentOS central platform. Call via MCP tool `{sk.name}`.

## Description
{sk.description}

## Parameters
| Parameter | Required | Description |
|-----------|----------|-------------|
{param_table if param_table else "| (none) | — | — |"}

## Usage in Cursor
Ask Cursor AI to call the AgentOS MCP tool `{sk.name}`:
```
@agentos call {sk.name} with service_name=MyService namespace=My.Namespace ...
```

## MCP Configuration
Add to `.cursor/mcp.json`:
```json
{{
  "mcpServers": {{
    "agentos": {{
      "type": "sse",
      "url": "https://your-agentos-server/mcp/sse"
    }}
  }}
}}
```
"""
        return {f".cursor/rules/{slug}.mdc": content}

    # ── Windsurf ──────────────────────────────────────────────────────────────

    def _windsurf_rule(self, sk, slug: str) -> dict[str, str]:
        """Creates a rule file under .windsurf/rules/"""
        params = sk.schema.get("input_schema", {}).get("properties", {})
        required = set(sk.schema.get("input_schema", {}).get("required", []))

        param_lines = "\n".join(
            f"  - `{k}` ({'required' if k in required else 'optional'}): {v.get('description', k)}"
            for k, v in params.items()
        )

        content = f"""# AgentOS Skill: {sk.name.replace("_", " ").title()}

## Trigger
Use this rule when: {_use_when_hint(sk)}

## Description
{sk.description}

## Parameters
{param_lines if param_lines else "  No parameters required."}

## How to Invoke
Tell Windsurf AI to use the AgentOS MCP tool `{sk.name}`.
Windsurf reads AgentOS tools from `.windsurf/mcp.json`:
```json
{{
  "mcpServers": {{
    "agentos": {{
      "command": "sse",
      "url": "https://your-agentos-server/mcp/sse"
    }}
  }}
}}
```

## Category
{getattr(sk, "category", "custom")} | Tags: {", ".join(getattr(sk, "tags", []) or [])}
"""
        return {f".windsurf/rules/{slug}.md": content}

    # ── Codex ─────────────────────────────────────────────────────────────────

    def _codex_instruction(self, sk, slug: str) -> dict[str, str]:
        """Creates an instruction file under .codex/"""
        params = sk.schema.get("input_schema", {}).get("properties", {})
        required = set(sk.schema.get("input_schema", {}).get("required", []))

        content = f"""# Skill: {sk.name.replace("_", " ").title()}

Source: AgentOS Platform (MCP tool `{sk.name}`)
Category: {getattr(sk, "category", "custom")}
Tags: {", ".join(getattr(sk, "tags", []) or [])}

## Purpose
{sk.description}

## Required Parameters
{chr(10).join(f"- {k}: {v.get('description', k)}" for k, v in params.items() if k in required) or "(none)"}

## Optional Parameters
{chr(10).join(f"- {k} [default: {v.get('default', '')}]: {v.get('description', k)}" for k, v in params.items() if k not in required) or "(none)"}

## How to Use
Call via AgentOS MCP: invoke tool `{sk.name}` with the parameters above.
"""
        return {f".codex/{slug}.md": content}

    # ── Claude ────────────────────────────────────────────────────────────────

    def _claude_skill(self, sk, slug: str) -> dict[str, str]:
        """
        Creates a SKILL.md under .claude/skills/<slug>/
        Claude Code reads these from the project directory.
        """
        params = sk.schema.get("input_schema", {}).get("properties", {})
        required = set(sk.schema.get("input_schema", {}).get("required", []))

        param_lines = "\n".join(
            f"- **{k}** ({'required' if k in required else 'optional'}): "
            f"{v.get('description', k)}"
            for k, v in params.items()
        )

        content = f"""---
name: {slug}
description: 'AgentOS: {sk.description[:180].replace(chr(39), chr(34))}'
user-invocable: true
---

# {sk.name.replace("_", " ").title()}

## Purpose
{sk.description}

## Parameters
{param_lines if param_lines else "No parameters required."}

## Usage
Invoke via AgentOS MCP server tool `{sk.name}`.
Configure Claude with `.claude/settings.json`:
```json
{{
  "mcpServers": {{
    "agentos": {{
      "type": "sse",
      "url": "https://your-agentos-server/mcp/sse"
    }}
  }}
}}
```
"""
        return {f".claude/skills/{slug}/SKILL.md": content}

    # ── Workspace-level instructions (works in all IDEs) ─────────────────────

    def _workspace_instructions(self, pack: SkillPack, skills: list) -> str:
        """
        Creates .github/instructions/agentos.instructions.md
        This is the universal file that all IDEs read as project context.
        """
        skill_list = "\n".join(
            f"- **{sk.name}**: {sk.description[:100]}"
            for sk in skills
        )

        return f"""---
description: >-
  AgentOS skill pack '{pack.label}' is installed in this project.
  Use when working with: {", ".join(pack.tags)}.
  These skills are available via the AgentOS MCP server.
applyTo: "**"
---

# AgentOS Skill Pack: {pack.label}

> Version {pack.version} | {pack.author}

{pack.description}

## Available Skills in This Pack
{skill_list}

## How to Use These Skills

### In VS Code (GitHub Copilot)
The skills are registered as MCP tools. Ask Copilot to use any skill by name.

### In Cursor
The `.cursor/rules/` folder contains one rule per skill.
Cursor AI will suggest the relevant skill based on your request.

### In Windsurf
The `.windsurf/rules/` folder contains one rule per skill.

### In Claude Code
The `.claude/skills/` folder contains SKILL.md files for each skill.

## MCP Server Configuration
All skills are served via the AgentOS MCP SSE server.
Replace `your-agentos-server` with your actual server hostname:

**VS Code** (`.vscode/mcp.json`):
```json
{{ "servers": {{ "agentos": {{ "type": "sse", "url": "https://your-agentos-server/mcp/sse" }} }} }}
```

**Cursor** (`.cursor/mcp.json`):
```json
{{ "mcpServers": {{ "agentos": {{ "type": "sse", "url": "https://your-agentos-server/mcp/sse" }} }} }}
```

**Windsurf / Codex**: Similar — check your IDE's MCP configuration docs.
"""

    def _pack_readme(self, pack: SkillPack, skills: list) -> str:
        """Index README so devs know what was installed."""
        rows = "\n".join(
            f"| {sk.name} | {sk.description[:60]} | {getattr(sk, 'category', '')} |"
            for sk in skills
        )
        return f"""# AgentOS Skill Pack: {pack.label}

> Installed by AgentOS Platform | Version {pack.version}

{pack.description}

## Skills in This Pack ({len(skills)} total)

| Skill Name | Description | Category |
|------------|-------------|----------|
{rows}

## Files Created
- `.github/skills/<name>/SKILL.md` — VS Code / GitHub Copilot
- `.github/instructions/agentos.instructions.md` — Universal workspace instructions
- `.cursor/rules/<name>.mdc` — Cursor
- `.windsurf/rules/<name>.md` — Windsurf
- `.codex/<name>.md` — OpenAI Codex
- `.claude/skills/<name>/SKILL.md` — Claude Code

## How to Update
Reinstall this pack to get the latest skill definitions:
```
GET https://your-agentos-server/api/v1/store/skill-packs/{pack.id}/download
```

## MCP Server
Connect your IDE to the AgentOS MCP server to use these skills live:
```
https://your-agentos-server/mcp/sse
```
"""

    # ── ZIP builder ───────────────────────────────────────────────────────────

    def build_zip(
        self,
        pack: SkillPack,
        ide_targets: list[str] | None = None,
    ) -> bytes:
        """Build a ZIP archive of all IDE files for the pack. Returns bytes."""
        files = self.build_file_tree(pack, ide_targets)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel_path, content in files.items():
                zf.writestr(rel_path, content)
        return buf.getvalue()


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _slugify(name: str) -> str:
    """Convert skill_name_with_underscores to skill-name-with-hyphens."""
    return re.sub(r"[^a-z0-9-]", "-", name.lower().replace("_", "-")).strip("-")


def _use_when_hint(sk) -> str:
    """Generate a 'use when' trigger hint from the skill description."""
    desc = sk.description.lower()
    name = sk.name.replace("_", " ")
    # Extract first verb phrase
    verbs = ["scaffold", "generate", "create", "build", "run", "test",
             "deploy", "configure", "setup", "search", "read", "write",
             "scan", "review", "migrate"]
    for v in verbs:
        if v in desc:
            return f"developer needs to {v} {name.replace(v, '').strip()}"
    return f"developer asks about {name}"


# Singleton installer
ide_installer = IDESkillInstaller()
