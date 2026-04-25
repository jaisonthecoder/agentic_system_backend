"""
layer3_skills/adports/github_connector_skills.py

GitHub Skills — powered by the Connector Framework
────────────────────────────────────────────────────
These skills are the connector-aware upgrade of the skills in custom_skills.py.
They resolve credentials in this priority order (no code changes needed):

  1. Explicit connector_id param passed by the agent/LLM
  2. Auto-detect: first connector whose name/url contains "github"
  3. Fallback: GITHUB_TOKEN from .env / settings
  4. Demo mode: realistic mock data (no credentials at all)

Default repo: jaisonthecoder/agentic_system_backend
  — Every skill that takes a `repo` param defaults to this repo.
  — Override per-call by passing repo="owner/name".
  — Change the system-wide default via DEFAULT_GITHUB_REPO below.

LLM-provider agnostic: no Anthropic/OpenAI SDK imported. All LLM calls
use get_llm_provider() from Layer 6.

Skills registered:
  github_get_user           — verify token, return authenticated user info
  github_list_repos         — list repos for a user or org
  github_list_prs           — list open/closed PRs in a repo
  github_get_pr_detail      — full PR metadata (title, labels, checks, reviewers)
  github_get_pr_diff        — raw unified diff of a PR (feeds PR Review Agent)
  github_post_pr_review     — APPROVE / REQUEST_CHANGES / COMMENT on a PR
  github_create_issue       — create a new issue with title, body, labels
  github_list_commits       — recent commits with author, message, SHA
  github_get_file_content   — read a file's contents from any branch
  github_search_code        — full-text code search across repos
"""
from __future__ import annotations
import json
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer3_skills.registry import skill
from config.settings import settings

# ─────────────────────────────────────────────────────────────────────────────
# Configuration — change DEFAULT_GITHUB_REPO to set your workspace default
# ─────────────────────────────────────────────────────────────────────────────

DEFAULT_GITHUB_REPO = "jaisonthecoder/agentic_system_backend"
GITHUB_API_BASE     = "https://api.github.com"

# ─────────────────────────────────────────────────────────────────────────────
# Internal helpers
# ─────────────────────────────────────────────────────────────────────────────

def _resolve_github(connector_id: str = "") -> "tuple[str, str]":
    """
    Returns (mode, token_or_connector_id) where mode is one of:
      'connector' — use ConnectorProxy identified by connector_id
      'token'     — use raw Bearer token from settings / env
      'demo'      — return mock data

    Skills call _get_headers() which handles all three modes transparently.
    """
    from src.layer6_infrastructure.connector_manager import connector_manager

    # 1. Explicit connector requested
    if connector_id:
        cfg = connector_manager._connectors.get(connector_id)
        if cfg:
            return "connector", connector_id

    # 2. Auto-detect: first GitHub connector registered in the UI
    cfg = connector_manager.find_by_system("github")
    if cfg:
        return "connector", cfg.id

    # 3. .env token fallback
    if settings.github_token:
        return "token", settings.github_token

    # 4. Demo mode
    return "demo", ""


async def _github_get(path: str, connector_id: str = "", params: dict | None = None) -> dict:
    """Perform a GET request against the GitHub API using the best available auth."""
    mode, value = _resolve_github(connector_id)

    if mode == "connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        proxy = connector_manager.get_proxy(value)
        return await proxy.get(path, params=params or {})

    if mode == "token":
        import httpx
        headers = {
            "Authorization": f"Bearer {value}",
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        async with httpx.AsyncClient(timeout=15, verify=False) as client:
            r = await client.get(f"{GITHUB_API_BASE}{path}",
                                 headers=headers, params=params or {})
            try:
                data = r.json()
                if isinstance(data, dict):
                    data["_status"] = r.status_code
                    return data
                return {"_data": data, "_status": r.status_code}
            except Exception:
                return {"_text": r.text[:500], "_status": r.status_code}

    return {"_demo": True}   # caller handles demo case


async def _github_post(path: str, body: dict, connector_id: str = "") -> dict:
    """Perform a POST request against the GitHub API."""
    mode, value = _resolve_github(connector_id)

    if mode == "connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        proxy = connector_manager.get_proxy(value)
        return await proxy.post(path, data=body)

    if mode == "token":
        import httpx
        headers = {
            "Authorization": f"Bearer {value}",
            "Accept": "application/vnd.github.v3+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
        }
        async with httpx.AsyncClient(timeout=15, verify=False) as client:
            r = await client.post(f"{GITHUB_API_BASE}{path}",
                                  headers=headers, json=body)
            try:
                data = r.json()
                if isinstance(data, dict):
                    data["_status"] = r.status_code
                    return data
                return {"_data": data, "_status": r.status_code}
            except Exception:
                return {"_text": r.text[:500], "_status": r.status_code}

    return {"_demo": True}


def _no_auth_msg(feature: str) -> str:
    return json.dumps({
        "error": f"No GitHub connector configured. {feature}",
        "how_to_fix": (
            "Option 1 (UI): Go to Connectors → Add Connector → pick GitHub template → paste your PAT. "
            "Option 2 (MCP): Call the configure_github tool with your token. "
            "Option 3 (.env): Set GITHUB_TOKEN=ghp_your_token in config/.env and restart."
        ),
        "default_repo": DEFAULT_GITHUB_REPO,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Skill 1 — Verify token / get authenticated user
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_get_user",
    description=(
        "Verify the GitHub connector token and return the authenticated user's "
        "username, name, public repo count, and plan. Use this to confirm GitHub "
        "is properly configured before running other GitHub skills."
    ),
)
async def github_get_user(connector_id: str = "") -> str:
    """connector_id: optional — leave blank to auto-detect the GitHub connector."""
    data = await _github_get("/user", connector_id)
    if data.get("_demo"):
        return _no_auth_msg("Cannot verify token without credentials.")
    if data.get("_status") == 401:
        return json.dumps({"error": "Invalid or expired token", "status": 401})
    return json.dumps({
        "login": data.get("login"),
        "name": data.get("name"),
        "email": data.get("email"),
        "public_repos": data.get("public_repos"),
        "plan": (data.get("plan") or {}).get("name"),
        "default_repo": DEFAULT_GITHUB_REPO,
        "status": "authenticated",
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 2 — List repos
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_list_repos",
    description=(
        "List GitHub repositories for the authenticated user or a specified org. "
        "Returns name, visibility, language, star count, and last push date."
    ),
)
async def github_list_repos(
    org: str = "",
    visibility: str = "all",
    per_page: int = 20,
    connector_id: str = "",
) -> str:
    """
    org: GitHub org name (e.g. 'jaisonthecoder'). Leave blank to list your own repos.
    visibility: all | public | private
    per_page: max 100
    """
    if org:
        path = f"/orgs/{org}/repos"
    else:
        path = "/user/repos"

    data = await _github_get(path, connector_id,
                              params={"visibility": visibility, "per_page": min(per_page, 100),
                                      "sort": "pushed"})
    if data.get("_demo"):
        return json.dumps([
            {"name": "agentic_system_backend", "full_name": DEFAULT_GITHUB_REPO,
             "visibility": "private", "language": "Python", "stargazers_count": 12,
             "pushed_at": "2026-04-23T08:00:00Z", "_demo": True},
        ], indent=2)

    items = data.get("_data", data if isinstance(data.get("_data"), list) else [])
    if "_data" in data and isinstance(data["_data"], list):
        items = data["_data"]
    elif isinstance(data, list):
        items = data
    else:
        items = []

    return json.dumps([
        {
            "name": r.get("name"),
            "full_name": r.get("full_name"),
            "visibility": r.get("visibility"),
            "language": r.get("language"),
            "stars": r.get("stargazers_count"),
            "pushed_at": r.get("pushed_at"),
            "default_branch": r.get("default_branch"),
        }
        for r in items
    ], indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 3 — List pull requests
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_list_prs",
    description=(
        f"List pull requests in a GitHub repository. Defaults to {DEFAULT_GITHUB_REPO}. "
        "Returns PR number, title, author, labels, merge-readiness, and created date."
    ),
)
async def github_list_prs(
    repo: str = DEFAULT_GITHUB_REPO,
    state: str = "open",
    per_page: int = 10,
    connector_id: str = "",
) -> str:
    """
    repo: owner/repo — defaults to jaisonthecoder/agentic_system_backend
    state: open | closed | all
    """
    data = await _github_get(
        f"/repos/{repo}/pulls",
        connector_id,
        params={"state": state, "per_page": min(per_page, 100)},
    )
    if data.get("_demo"):
        return json.dumps([
            {"number": 12, "title": "feat: add connector framework",
             "author": "jaisonthecoder", "state": "open",
             "labels": ["enhancement"], "created_at": "2026-04-22T10:00:00Z",
             "_demo": True},
        ], indent=2)

    items = data.get("_data", []) if isinstance(data.get("_data"), list) else []
    return json.dumps([
        {
            "number": pr.get("number"),
            "title": pr.get("title"),
            "author": (pr.get("user") or {}).get("login"),
            "state": pr.get("state"),
            "labels": [l.get("name") for l in (pr.get("labels") or [])],
            "draft": pr.get("draft"),
            "mergeable_state": pr.get("mergeable_state"),
            "created_at": pr.get("created_at"),
            "url": pr.get("html_url"),
        }
        for pr in items
    ], indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 4 — Get PR detail
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_get_pr_detail",
    description=(
        f"Fetch full metadata for a specific pull request. Defaults to {DEFAULT_GITHUB_REPO}. "
        "Returns title, description, reviewers, labels, checks, file change count, and URLs."
    ),
)
async def github_get_pr_detail(
    pr_number: int,
    repo: str = DEFAULT_GITHUB_REPO,
    connector_id: str = "",
) -> str:
    """pr_number: the PR integer number (e.g. 42)"""
    data = await _github_get(f"/repos/{repo}/pulls/{pr_number}", connector_id)
    if data.get("_demo"):
        return json.dumps({
            "number": pr_number, "repo": repo,
            "title": "feat: add async support to UserService",
            "author": "dev-alice", "state": "open",
            "additions": 124, "deletions": 31, "changed_files": 4,
            "body": "Migrates auth service to async/await patterns.",
            "labels": ["enhancement", "backend"],
            "draft": False, "_demo": True,
        }, indent=2)

    return json.dumps({
        "number": data.get("number"),
        "repo": repo,
        "title": data.get("title"),
        "author": (data.get("user") or {}).get("login"),
        "state": data.get("state"),
        "body": data.get("body", "")[:1000],
        "additions": data.get("additions"),
        "deletions": data.get("deletions"),
        "changed_files": data.get("changed_files"),
        "labels": [l.get("name") for l in (data.get("labels") or [])],
        "draft": data.get("draft"),
        "mergeable": data.get("mergeable"),
        "base_branch": (data.get("base") or {}).get("ref"),
        "head_branch": (data.get("head") or {}).get("ref"),
        "url": data.get("html_url"),
        "created_at": data.get("created_at"),
        "updated_at": data.get("updated_at"),
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 5 — Get PR diff (raw unified diff — feeds PR Review Agent)
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_get_pr_diff",
    description=(
        f"Fetch the raw unified diff of a pull request. Defaults to {DEFAULT_GITHUB_REPO}. "
        "Use this to feed into the PR Review Agent or to analyse code changes directly."
    ),
)
async def github_get_pr_diff(
    pr_number: int,
    repo: str = DEFAULT_GITHUB_REPO,
    connector_id: str = "",
) -> str:
    """Returns the raw .diff text of the PR, truncated to 12000 chars."""
    mode, value = _resolve_github(connector_id)

    if mode == "demo":
        return (
            f"diff --git a/src/UserService.cs b/src/UserService.cs\n"
            f"--- a/src/UserService.cs\n+++ b/src/UserService.cs\n"
            f"@@ -10,7 +10,7 @@ public class UserService {{\n"
            f"-    public User GetUser(int id) {{\n"
            f"+    public async Task<User> GetUserAsync(int id) {{\n"
            f"         return await _repo.FindByIdAsync(id);\n"
            f"     }}\n"
            f"[demo diff — configure GitHub connector for real diffs]"
        )

    # Diff requires a special Accept header — bypass ConnectorProxy for this one
    import httpx
    if mode == "connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        cfg = connector_manager._connectors.get(value)
        creds = cfg.get_credentials() if cfg else {}
        token = creds.get("token", "")
    else:
        token = value   # raw token from settings

    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.diff",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    async with httpx.AsyncClient(timeout=30, verify=False) as client:
        r = await client.get(
            f"{GITHUB_API_BASE}/repos/{repo}/pulls/{pr_number}",
            headers=headers,
        )
        if r.status_code == 200:
            return r.text[:12000]
        return json.dumps({"error": f"HTTP {r.status_code}", "body": r.text[:300]})


# ─────────────────────────────────────────────────────────────────────────────
# Skill 6 — Post PR review
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_post_pr_review",
    description=(
        f"Post a code review on a GitHub pull request. Defaults to {DEFAULT_GITHUB_REPO}. "
        "verdict must be APPROVE, REQUEST_CHANGES, or COMMENT."
    ),
)
async def github_post_pr_review(
    pr_number: int,
    body: str,
    verdict: str = "COMMENT",
    repo: str = DEFAULT_GITHUB_REPO,
    connector_id: str = "",
) -> str:
    """verdict: APPROVE | REQUEST_CHANGES | COMMENT"""
    valid = {"APPROVE", "REQUEST_CHANGES", "COMMENT"}
    verdict = verdict.upper()
    if verdict not in valid:
        return json.dumps({"error": f"verdict must be one of {valid}"})

    data = await _github_post(
        f"/repos/{repo}/pulls/{pr_number}/reviews",
        {"body": body, "event": verdict},
        connector_id,
    )
    if data.get("_demo"):
        print(f"    [GitHub Mock] Posted {verdict} on {repo} PR#{pr_number}")
        return json.dumps({"posted": True, "verdict": verdict, "_demo": True})
    return json.dumps({
        "posted": True,
        "review_id": data.get("id"),
        "verdict": data.get("state"),
        "url": data.get("html_url"),
        "status": data.get("_status"),
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 7 — Create issue
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_create_issue",
    description=(
        f"Create a new GitHub issue. Defaults to {DEFAULT_GITHUB_REPO}. "
        "Returns the issue number and URL."
    ),
)
async def github_create_issue(
    title: str,
    body: str = "",
    labels: str = "",
    assignees: str = "",
    repo: str = DEFAULT_GITHUB_REPO,
    connector_id: str = "",
) -> str:
    """
    labels: comma-separated, e.g. "bug,help wanted"
    assignees: comma-separated GitHub usernames
    """
    payload: dict = {"title": title, "body": body}
    if labels:
        payload["labels"] = [l.strip() for l in labels.split(",") if l.strip()]
    if assignees:
        payload["assignees"] = [a.strip() for a in assignees.split(",") if a.strip()]

    data = await _github_post(f"/repos/{repo}/issues", payload, connector_id)
    if data.get("_demo"):
        return json.dumps({"created": True, "number": 99, "title": title,
                           "url": f"https://github.com/{repo}/issues/99", "_demo": True})
    return json.dumps({
        "created": True,
        "number": data.get("number"),
        "title": data.get("title"),
        "url": data.get("html_url"),
        "status": data.get("_status"),
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 8 — List commits
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_list_commits",
    description=(
        f"List recent commits in a GitHub repository. Defaults to {DEFAULT_GITHUB_REPO}. "
        "Returns SHA, author, date, and commit message."
    ),
)
async def github_list_commits(
    repo: str = DEFAULT_GITHUB_REPO,
    branch: str = "",
    per_page: int = 10,
    connector_id: str = "",
) -> str:
    params: dict = {"per_page": min(per_page, 100)}
    if branch:
        params["sha"] = branch

    data = await _github_get(f"/repos/{repo}/commits", connector_id, params=params)
    if data.get("_demo"):
        return json.dumps([
            {"sha": "abc1234", "author": "jaisonthecoder",
             "message": "feat: add connector framework",
             "date": "2026-04-23T08:00:00Z", "_demo": True},
        ], indent=2)

    items = data.get("_data", []) if isinstance(data.get("_data"), list) else []
    return json.dumps([
        {
            "sha": c.get("sha", "")[:8],
            "full_sha": c.get("sha"),
            "author": ((c.get("commit") or {}).get("author") or {}).get("name"),
            "github_user": (c.get("author") or {}).get("login"),
            "message": ((c.get("commit") or {}).get("message") or "")[:100],
            "date": ((c.get("commit") or {}).get("author") or {}).get("date"),
        }
        for c in items
    ], indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill 9 — Get file content
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_get_file_content",
    description=(
        f"Read the contents of any file in a GitHub repository. "
        f"Defaults to {DEFAULT_GITHUB_REPO}. "
        "Use this to inspect source code, config files, or documentation."
    ),
)
async def github_get_file_content(
    path: str,
    repo: str = DEFAULT_GITHUB_REPO,
    branch: str = "",
    connector_id: str = "",
) -> str:
    """
    path: file path relative to repo root, e.g. 'src/api.py' or 'README.md'
    branch: branch name; defaults to the repo's default branch
    """
    import base64
    params = {}
    if branch:
        params["ref"] = branch

    data = await _github_get(f"/repos/{repo}/contents/{path}", connector_id, params=params)
    if data.get("_demo"):
        return f"# {path}\n[Demo mode — configure GitHub connector to read real files]\n"
    if data.get("_status", 200) == 404:
        return json.dumps({"error": f"File not found: {path} in {repo}"})
    if data.get("encoding") == "base64" and data.get("content"):
        try:
            decoded = base64.b64decode(data["content"].replace("\n", "")).decode("utf-8")
            return decoded[:8000]  # cap at 8k chars
        except Exception as e:
            return json.dumps({"error": f"Could not decode file: {e}"})
    return json.dumps({"name": data.get("name"), "size": data.get("size"),
                       "type": data.get("type"), "url": data.get("html_url")})


# ─────────────────────────────────────────────────────────────────────────────
# Skill 10 — Search code
# ─────────────────────────────────────────────────────────────────────────────

@skill(
    name="github_search_code",
    description=(
        "Search GitHub code across repositories using GitHub's code search. "
        "Useful for finding usage patterns, security issues, or specific implementations. "
        f"Scope to a repo by including 'repo:{DEFAULT_GITHUB_REPO}' in the query."
    ),
)
async def github_search_code(
    query: str,
    per_page: int = 5,
    connector_id: str = "",
) -> str:
    """
    query: GitHub code search query, e.g. 'ConnectorProxy repo:jaisonthecoder/agentic_system_backend'
    per_page: max results (max 30 for code search)
    """
    data = await _github_get(
        "/search/code",
        connector_id,
        params={"q": query, "per_page": min(per_page, 30)},
    )
    if data.get("_demo"):
        return json.dumps({
            "total_count": 1,
            "items": [{"path": "src/layer6_infrastructure/connector_manager.py",
                       "repository": DEFAULT_GITHUB_REPO, "_demo": True}],
        }, indent=2)
    if data.get("_status") == 403:
        return json.dumps({"error": "Rate limited or code search requires token with repo scope"})
    return json.dumps({
        "total_count": data.get("total_count"),
        "items": [
            {
                "path": item.get("path"),
                "name": item.get("name"),
                "repository": (item.get("repository") or {}).get("full_name"),
                "url": item.get("html_url"),
            }
            for item in (data.get("items") or [])
        ],
    }, indent=2)


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group — auto-registers when this module is imported
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="github",
    label="GitHub Integration",
    icon="🐙",
    description=(
        "Full GitHub API powered by the Connector Framework — "
        "PRs, diffs, reviews, issues, commits, file content, and code search. "
        f"Default repo: {DEFAULT_GITHUB_REPO}"
    ),
    category="developer-tools",
    connector_type="github",
    members=[
        "github_get_user",
        "github_list_repos",
        "github_list_prs",
        "github_get_pr_detail",
        "github_get_pr_diff",
        "github_post_pr_review",
        "github_create_issue",
        "github_list_commits",
        "github_get_file_content",
        "github_search_code",
    ],
    tags=["github", "source-control", "pr-review", "connector"],
    source="python",
))
