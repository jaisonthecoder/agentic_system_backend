"""
layer0_interface/mcp_servers/jira_mcp.py

Jira MCP Server — wraps Jira REST API v3 as MCP tools.
Supports: Create epics, stories, technical tasks; transition tickets;
          add comments; link commits; bulk-create from story lists.

Configure via .env:
  JIRA_URL=https://adports.atlassian.net
  JIRA_EMAIL=bot@adports.ae
  JIRA_TOKEN=ATATT-xxxxxxxxx
"""
from __future__ import annotations
import os
import base64
import httpx
from src.layer3_skills.registry import skill


_BASE  = os.getenv("JIRA_URL", "")
_EMAIL = os.getenv("JIRA_EMAIL", "")
_TOKEN = os.getenv("JIRA_TOKEN", "")


def _auth_header() -> dict:
    if not (_EMAIL and _TOKEN):
        return {}
    token = base64.b64encode(f"{_EMAIL}:{_TOKEN}".encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json"}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(base_url=_BASE, headers=_auth_header(), timeout=30)


def _not_configured() -> bool:
    return not (_BASE and _EMAIL and _TOKEN)


@skill(
    name="jira_create_epic",
    description="Create a Jira epic in a project from a BRD bounded context",
    category="developer-tools",
    icon="🎯",
)
async def jira_create_epic(
    project_key: str,
    summary: str,
    description: str = "",
    labels: str = "",
) -> str:
    if _not_configured():
        return "[Jira] JIRA_URL / JIRA_EMAIL / JIRA_TOKEN not configured in .env"
    label_list = [l.strip() for l in labels.split(",") if l.strip()]
    async with _client() as c:
        r = await c.post("/rest/api/3/issue", json={
            "fields": {
                "project": {"key": project_key},
                "summary": summary,
                "description": {
                    "type": "doc", "version": 1,
                    "content": [{"type": "paragraph", "content": [{"type": "text", "text": description}]}],
                },
                "issuetype": {"name": "Epic"},
                "labels": label_list,
            }
        })
        if r.is_success:
            d = r.json()
            return f"Epic created: {d['key']} — {_BASE}/browse/{d['key']}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="jira_create_story",
    description="Create a Jira user story with Gherkin acceptance criteria and story point estimate",
    category="developer-tools",
    icon="📖",
)
async def jira_create_story(
    project_key: str,
    summary: str,
    description: str = "",
    acceptance_criteria: str = "",
    story_points: int = 3,
    labels: str = "",
    epic_key: str = "",
) -> str:
    if _not_configured():
        return "[Jira] Not configured"
    label_list = [l.strip() for l in labels.split(",") if l.strip()]
    full_desc = description
    if acceptance_criteria:
        full_desc += f"\n\n**Acceptance Criteria:**\n{acceptance_criteria}"

    fields: dict = {
        "project": {"key": project_key},
        "summary": summary,
        "description": {
            "type": "doc", "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": full_desc}]}],
        },
        "issuetype": {"name": "Story"},
        "labels": label_list,
        "story_points": story_points,
    }
    if epic_key:
        fields["customfield_10014"] = epic_key  # Epic link field

    async with _client() as c:
        r = await c.post("/rest/api/3/issue", json={"fields": fields})
        if r.is_success:
            d = r.json()
            return f"Story created: {d['key']} — {_BASE}/browse/{d['key']}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="jira_transition_ticket",
    description="Transition a Jira ticket to a new status (e.g. In Progress, In Review, Done)",
    category="developer-tools",
    icon="🔄",
)
async def jira_transition_ticket(ticket_id: str, transition_name: str) -> str:
    if _not_configured():
        return "[Jira] Not configured"
    async with _client() as c:
        # Get available transitions
        tr = await c.get(f"/rest/api/3/issue/{ticket_id}/transitions")
        if not tr.is_success:
            return f"Could not fetch transitions: {tr.status_code}"
        transitions = tr.json().get("transitions", [])
        match = next((t for t in transitions if t["name"].lower() == transition_name.lower()), None)
        if not match:
            names = [t["name"] for t in transitions]
            return f"Transition '{transition_name}' not found. Available: {names}"
        r = await c.post(f"/rest/api/3/issue/{ticket_id}/transitions",
                         json={"transition": {"id": match["id"]}})
        if r.status_code in (200, 204):
            return f"Ticket {ticket_id} transitioned to '{transition_name}'"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="jira_add_comment",
    description="Add a comment to a Jira ticket (e.g. implementation plan, PR link)",
    category="developer-tools",
    icon="💬",
)
async def jira_add_comment(ticket_id: str, comment: str) -> str:
    if _not_configured():
        return "[Jira] Not configured"
    async with _client() as c:
        r = await c.post(f"/rest/api/3/issue/{ticket_id}/comment", json={
            "body": {
                "type": "doc", "version": 1,
                "content": [{"type": "paragraph", "content": [{"type": "text", "text": comment}]}],
            }
        })
        if r.is_success:
            return f"Comment added to {ticket_id}"
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="jira_get_ticket",
    description="Fetch a Jira ticket's full details including summary, description, acceptance criteria, and status",
    category="developer-tools",
    icon="🔍",
)
async def jira_get_ticket(ticket_id: str) -> str:
    if _not_configured():
        return "[Jira] Not configured"
    async with _client() as c:
        r = await c.get(f"/rest/api/3/issue/{ticket_id}")
        if r.is_success:
            d = r.json()
            f = d.get("fields", {})
            return (
                f"Ticket: {d['key']}\n"
                f"Summary: {f.get('summary')}\n"
                f"Status: {f.get('status', {}).get('name')}\n"
                f"Type: {f.get('issuetype', {}).get('name')}\n"
                f"Points: {f.get('story_points') or f.get('customfield_10016')}\n"
                f"Assignee: {(f.get('assignee') or {}).get('displayName', 'Unassigned')}\n"
            )
        return f"Error {r.status_code}: {r.text}"


@skill(
    name="jira_list_tickets",
    description="List Jira tickets in a project filtered by status and labels",
    category="developer-tools",
    icon="📋",
)
async def jira_list_tickets(
    project_key: str,
    status: str = "To Do",
    label: str = "",
    max_results: int = 20,
) -> str:
    if _not_configured():
        return "[Jira] Not configured"
    jql = f'project = {project_key} AND status = "{status}"'
    if label:
        jql += f' AND labels = "{label}"'
    jql += " ORDER BY created DESC"
    async with _client() as c:
        r = await c.get("/rest/api/3/search",
                        params={"jql": jql, "maxResults": max_results, "fields": "summary,status,issuetype,assignee"})
        if r.is_success:
            issues = r.json().get("issues", [])
            if not issues:
                return f"No tickets found matching: {jql}"
            lines = [f"Found {len(issues)} ticket(s):"]
            for i in issues:
                f_ = i.get("fields", {})
                lines.append(f"  {i['key']}: {f_.get('summary','')[:60]} [{f_.get('status',{}).get('name')}]")
            return "\n".join(lines)
        return f"Error {r.status_code}: {r.text}"
