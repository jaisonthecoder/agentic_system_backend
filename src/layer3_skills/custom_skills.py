"""
layer3_skills/custom_skills.py

Tool Connectors: GitHub, Jira, Slack.
All use the @skill decorator — schemas auto-generated.
In demo mode, these return realistic mock data.
"""
from __future__ import annotations
import os, sys, json
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from src.layer3_skills.registry import skill
from config.settings import settings


# ─────────────────────────────────────────────────────────────────────────────
# GitHub Connector
# ─────────────────────────────────────────────────────────────────────────────

@skill(name="github_get_pr", description="Fetch a GitHub pull request with its diff and metadata")
async def github_get_pr(repo: str, pr_number: int) -> str:
    if not settings.github_token:
        # Demo mode — return realistic mock data
        return json.dumps({
            "number": pr_number,
            "title": f"feat: add async support to UserService",
            "author": "dev-alice",
            "state": "open",
            "additions": 124,
            "deletions": 31,
            "files_changed": 4,
            "diff_summary": "Modified UserService to support async/await. "
                            "Added new AsyncUserRepository. "
                            "Updated tests to use pytest-asyncio. "
                            "Removed deprecated sync methods.",
            "test_status": "passing",
        })

    import httpx
    async with httpx.AsyncClient(verify=False) as client:
        r = await client.get(
            f"https://api.github.com/repos/{repo}/pulls/{pr_number}",
            headers={"Authorization": f"Bearer {settings.github_token}"},
        )
        return r.text


@skill(name="github_post_review", description="Post a code review comment on a GitHub pull request")
async def github_post_review(repo: str, pr_number: int, body: str, verdict: str) -> str:
    """verdict: APPROVE | REQUEST_CHANGES | COMMENT"""
    if not settings.github_token:
        print(f"    [GitHub Mock] Posted {verdict} review on PR #{pr_number}")
        return f"Review posted successfully (mock). Verdict: {verdict}"

    import httpx
    async with httpx.AsyncClient(verify=False) as client:
        payload = {"body": body, "event": verdict}
        r = await client.post(
            f"https://api.github.com/repos/{repo}/pulls/{pr_number}/reviews",
            headers={"Authorization": f"Bearer {settings.github_token}"},
            json=payload,
        )
        return f"Review posted. Status: {r.status_code}"


# ─────────────────────────────────────────────────────────────────────────────
# Jira Connector
# ─────────────────────────────────────────────────────────────────────────────

@skill(name="jira_get_ticket", description="Fetch a Jira ticket by its key (e.g. PROJ-42)")
async def jira_get_ticket(key: str) -> str:
    if not settings.jira_token:
        return json.dumps({
            "key": key,
            "summary": f"Implement async user authentication for {key}",
            "status": "In Progress",
            "assignee": "dev-alice",
            "priority": "High",
            "description": "Migrate the auth service to use async patterns for better throughput.",
        })

    import httpx
    async with httpx.AsyncClient(verify=False) as client:
        r = await client.get(
            f"{settings.jira_url}/rest/api/3/issue/{key}",
            headers={"Authorization": f"Bearer {settings.jira_token}"},
        )
        return r.text


@skill(name="jira_create_ticket", description="Create a new Jira ticket in a project")
async def jira_create_ticket(project_key: str, summary: str, description: str, issue_type: str) -> str:
    if not settings.jira_token:
        mock_key = f"{project_key}-{99}"
        print(f"    [Jira Mock] Created ticket {mock_key}: {summary}")
        return json.dumps({"key": mock_key, "summary": summary, "status": "created"})

    import httpx
    async with httpx.AsyncClient(verify=False) as client:
        payload = {
            "fields": {
                "project": {"key": project_key},
                "summary": summary,
                "description": {"type": "doc", "version": 1, "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": description}]}
                ]},
                "issuetype": {"name": issue_type},
            }
        }
        r = await client.post(
            f"{settings.jira_url}/rest/api/3/issue",
            headers={"Authorization": f"Bearer {settings.jira_token}"},
            json=payload,
        )
        return r.text


# ─────────────────────────────────────────────────────────────────────────────
# Slack Connector
# ─────────────────────────────────────────────────────────────────────────────

@skill(name="slack_send_message", description="Send a message to a Slack channel")
async def slack_send_message(channel: str, message: str) -> str:
    if not settings.slack_bot_token:
        print(f"    [Slack Mock] #{channel}: {message[:80]}…")
        return f"Message sent to #{channel} (mock)"

    import httpx
    async with httpx.AsyncClient(verify=False) as client:
        r = await client.post(
            "https://slack.com/api/chat.postMessage",
            headers={"Authorization": f"Bearer {settings.slack_bot_token}"},
            json={"channel": channel, "text": message},
        )
        data = r.json()
        return "ok" if data.get("ok") else f"Error: {data.get('error')}"


# ─────────────────────────────────────────────────────────────────────────────
# Skill Groups
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="github-legacy",
    label="GitHub (Legacy)",
    icon="🐙",
    description="Legacy GitHub skills using .env token. Use the GitHub Integration group for the full connector-based suite.",
    category="developer-tools",
    connector_type="github",
    members=["github_get_pr", "github_post_review"],
    tags=["github", "source-control", "legacy"],
    source="python",
))

skill_group_registry.register(SkillGroup(
    id="jira",
    label="Jira",
    icon="🎫",
    description="Atlassian Jira integration — fetch tickets and create new ones.",
    category="communication",
    connector_type="jira",
    members=["jira_get_ticket", "jira_create_ticket"],
    tags=["jira", "atlassian", "project-management", "tickets"],
    source="python",
))

skill_group_registry.register(SkillGroup(
    id="slack",
    label="Slack",
    icon="💬",
    description="Slack messaging — post messages to any channel.",
    category="communication",
    connector_type="slack",
    members=["slack_send_message"],
    tags=["slack", "messaging", "notification"],
    source="python",
))
