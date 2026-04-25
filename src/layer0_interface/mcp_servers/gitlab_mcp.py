"""
layer0_interface/mcp_servers/gitlab_mcp.py

GitLab MCP Server — wraps the GitLab REST API v4 as MCP tools.
Consumable by: the Portal's specialist agents, Copilot, Cursor, Claude Code.

Configure via .env:
  GITLAB_URL=https://gitlab.adports.ae
  GITLAB_TOKEN=glpat-xxxxxxxxxxxx
"""
from __future__ import annotations
import os
import httpx
from src.layer3_skills.registry import skill


_BASE = os.getenv("GITLAB_URL", "https://gitlab.com")
_TOKEN = os.getenv("GITLAB_TOKEN", "")
_HEADERS = {"PRIVATE-TOKEN": _TOKEN, "Content-Type": "application/json"}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=_BASE, headers=_HEADERS, timeout=30)


@skill(
    name="gitlab_create_project",
    description="Create a new GitLab project (repository) in a given namespace",
    category="developer-tools",
    icon="📁",
)
async def gitlab_create_project(
    name: str,
    namespace_id: str,
    description: str = "",
    visibility: str = "private",
) -> str:
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set — configure in .env"
    async with _client() as c:
        r = await c.post("/api/v4/projects", json={
            "name": name,
            "namespace_id": namespace_id,
            "description": description,
            "visibility": visibility,
            "initialize_with_readme": True,
            "default_branch": "main",
        })
        if r.is_success:
            d = r.json()
            return f"Created: {d.get('web_url')} (id: {d.get('id')})"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="gitlab_protect_branch",
    description="Protect a branch in a GitLab project to enforce merge request workflow",
    category="developer-tools",
    icon="🛡️",
)
async def gitlab_protect_branch(
    project_id: str,
    branch: str = "main",
    push_access_level: int = 0,
    merge_access_level: int = 40,
) -> str:
    """access_level: 0=no access, 30=developer, 40=maintainer"""
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set"
    async with _client() as c:
        r = await c.post(f"/api/v4/projects/{project_id}/protected_branches", json={
            "name": branch,
            "push_access_level": push_access_level,
            "merge_access_level": merge_access_level,
            "allow_force_push": False,
        })
        if r.is_success:
            return f"Branch '{branch}' protected in project {project_id}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="gitlab_trigger_pipeline",
    description="Trigger a GitLab CI pipeline on a specific ref (branch or tag)",
    category="developer-tools",
    icon="▶️",
)
async def gitlab_trigger_pipeline(project_id: str, ref: str = "main") -> str:
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set"
    async with _client() as c:
        r = await c.post(f"/api/v4/projects/{project_id}/pipeline", json={"ref": ref})
        if r.is_success:
            d = r.json()
            return f"Pipeline #{d.get('id')} triggered: {d.get('web_url')} — status: {d.get('status')}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="gitlab_get_pipeline_status",
    description="Get the status of the latest pipeline for a project branch",
    category="developer-tools",
    icon="📊",
)
async def gitlab_get_pipeline_status(project_id: str, ref: str = "main") -> str:
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set"
    async with _client() as c:
        r = await c.get(f"/api/v4/projects/{project_id}/pipelines",
                        params={"ref": ref, "per_page": 1, "order_by": "id", "sort": "desc"})
        if r.is_success and r.json():
            p = r.json()[0]
            return f"Pipeline #{p['id']} on '{ref}': {p['status']} — {p.get('web_url')}"
        return "No pipelines found" if r.is_success else f"Error {r.status_code}: {r.text}"


@skill(
    name="gitlab_create_merge_request",
    description="Open a merge request from a source branch to a target branch in GitLab",
    category="developer-tools",
    icon="🔀",
)
async def gitlab_create_merge_request(
    project_id: str,
    source_branch: str,
    target_branch: str = "main",
    title: str = "",
    description: str = "",
) -> str:
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set"
    async with _client() as c:
        r = await c.post(f"/api/v4/projects/{project_id}/merge_requests", json={
            "source_branch": source_branch,
            "target_branch": target_branch,
            "title": title or f"MR: {source_branch} → {target_branch}",
            "description": description,
            "remove_source_branch": True,
            "squash": False,
        })
        if r.is_success:
            d = r.json()
            return f"MR #{d.get('iid')} created: {d.get('web_url')}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="gitlab_set_project_variable",
    description="Set a CI/CD variable in a GitLab project (for pipeline secrets)",
    category="developer-tools",
    icon="🔑",
)
async def gitlab_set_project_variable(
    project_id: str,
    key: str,
    value: str,
    masked: bool = True,
    protected: bool = True,
) -> str:
    if not _TOKEN:
        return "[GitLab] GITLAB_TOKEN not set"
    async with _client() as c:
        r = await c.post(f"/api/v4/projects/{project_id}/variables", json={
            "key": key,
            "value": value,
            "masked": masked,
            "protected": protected,
            "variable_type": "env_var",
        })
        if r.is_success:
            return f"Variable '{key}' set in project {project_id} (masked={masked})"
        return f"Error {r.status_code}: {r.text}"
