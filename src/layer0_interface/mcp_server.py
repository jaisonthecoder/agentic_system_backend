"""
layer0_interface/mcp_server.py

Expose THIS Agentic System AS an MCP Server — Layer 0
───────────────────────────────────────────────────────
MCP SSE Transport (how Claude Desktop / VS Code / Cursor connect):

  Step 1 — Client opens SSE stream:
    GET http://localhost:8000/mcp/sse
    ← Server immediately sends:  event: endpoint
                                  data: http://localhost:8000/mcp/messages?session_id=<uuid>

  Step 2 — Client sends JSON-RPC requests to the session endpoint:
    POST http://localhost:8000/mcp/messages?session_id=<uuid>
    Body: { "jsonrpc":"2.0", "id":1, "method":"initialize", "params":{...} }

  Step 3 — Server sends JSON-RPC response back through the SSE stream:
    data: { "jsonrpc":"2.0", "id":1, "result":{...} }

  Step 4 — Client repeats Step 2 for tools/list, tools/call, etc.

This is the standard MCP SSE transport (MCP spec 2024-11-05).
Each client gets its own session queue — fully concurrent.

JSON-RPC Transport (Postman / curl testing):
  POST http://localhost:8000/mcp/
"""
from __future__ import annotations
import json
import uuid
import asyncio
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from fastapi import APIRouter, Query
from fastapi.requests import Request
from fastapi.responses import StreamingResponse, JSONResponse
from pydantic import BaseModel
from typing import Union

from src.layer3_skills.registry import skill_registry
from src.layer5_observability.tracer import metrics_collector
from src.layer6_infrastructure.db import db


# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "agentos", "version": "1.0.0"}

# Tools this system exposes to MCP clients (Claude Desktop, VS Code, Cursor, etc.)
EXPOSED_TOOLS = [
    {
        "name": "run_agent",
        "description": (
            "Run an AI agent with a plain-English goal. The system automatically decomposes "
            "the goal, selects the right agent type (autonomous / pipeline / assistant), "
            "executes skills (GitHub, Jira, Slack, web search, code execution), "
            "and returns the full result."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {
                    "type": "string",
                    "description": "Plain-English goal, e.g. 'Review PR #42 in acme/api and post feedback'",
                },
                "user_id": {
                    "type": "string",
                    "description": "Caller identity for audit trail",
                    "default": "mcp-client",
                },
                "user_roles": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Roles for policy checks, e.g. ['USER', 'LEAD']",
                    "default": ["USER", "LEAD"],
                },
            },
            "required": ["goal"],
        },
    },
    {
        "name": "get_task_status",
        "description": "Check the status and result of a background task by its ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "task_id": {"type": "integer", "description": "The numeric task ID returned by run_agent or create_task"},
            },
            "required": ["task_id"],
        },
    },
    {
        "name": "list_skills",
        "description": "List all skills (tools) registered in this AgentOS instance.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_metrics",
        "description": "Get live observability metrics: run count, success rate, avg latency, total cost.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    # ── Connector management tools (usable from any MCP client) ──────────────
    {
        "name": "configure_github",
        "description": (
            "Configure a GitHub connector in AgentOS using a Personal Access Token (PAT). "
            "Once configured, all GitHub skills (list PRs, get diffs, post reviews, etc.) "
            "will use this connector automatically. "
            "The default repo is jaisonthecoder/agentic_system_backend but you can override it. "
            "Get a PAT from: github.com → Settings → Developer settings → Personal access tokens."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "token": {
                    "type": "string",
                    "description": "GitHub Personal Access Token (starts with ghp_ or github_pat_)",
                },
                "name": {
                    "type": "string",
                    "description": "Connector name (default: 'github')",
                    "default": "github",
                },
                "default_repo": {
                    "type": "string",
                    "description": "Default repository in owner/repo format (default: jaisonthecoder/agentic_system_backend)",
                    "default": "jaisonthecoder/agentic_system_backend",
                },
            },
            "required": ["token"],
        },
    },
    {
        "name": "list_connectors",
        "description": (
            "List all configured connectors in AgentOS — GitHub, Jira, Slack, REST APIs, etc. "
            "Returns name, type, status (connected/error/untested), and which skills use each connector. "
            "Use this to check what's configured before running agent tasks."
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "test_connector",
        "description": (
            "Test a connector's connectivity and verify credentials. "
            "For GitHub: calls /user and returns the authenticated username. "
            "For Jira: calls /myself and returns the account name. "
            "Returns detailed status including any error message."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "connector_id": {
                    "type": "string",
                    "description": "The connector ID (from list_connectors) — OR use system name like 'github'",
                },
            },
            "required": ["connector_id"],
        },
    },
    {
        "name": "create_connector",
        "description": (
            "Create a new connector to any external system. "
            "Supports REST APIs, databases, messaging systems, and more. "
            "For GitHub use configure_github instead (it pre-fills the right settings). "
            "For custom REST APIs, set type=rest, auth_type=bearer or api_key, and provide credentials."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name":      {"type": "string", "description": "Unique connector name, e.g. 'my_jira'"},
                "type":      {"type": "string", "description": "rest | database | storage | messaging", "default": "rest"},
                "base_url":  {"type": "string", "description": "Base URL, e.g. https://api.example.com"},
                "auth_type": {"type": "string", "description": "none | bearer | api_key | basic", "default": "bearer"},
                "token":     {"type": "string", "description": "Bearer token (if auth_type=bearer)"},
                "api_key":   {"type": "string", "description": "API key value (if auth_type=api_key)"},
                "api_key_header": {"type": "string", "description": "Header name for API key (default: X-API-Key)", "default": "X-API-Key"},
                "username":  {"type": "string", "description": "Username (if auth_type=basic)"},
                "password":  {"type": "string", "description": "Password (if auth_type=basic)"},
                "timeout_s": {"type": "integer", "description": "Request timeout in seconds (default: 30)", "default": 30},
            },
            "required": ["name", "base_url"],
        },
    },
    {
        "name": "delete_connector",
        "description": "Delete a connector by ID or system name (e.g. 'github'). This removes it from the registry and Postgres.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "connector_id": {"type": "string", "description": "Connector ID from list_connectors, or system name like 'github'"},
            },
            "required": ["connector_id"],
        },
    },
    {
        "name": "list_connector_templates",
        "description": (
            "List available connector templates with pre-filled settings. "
            "Templates exist for: GitHub, Jira, Slack, GitLab, and generic REST API. "
            "Use a template with create_connector to avoid having to know base URLs and header formats."
        ),
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    # ── .NET app generation ────────────────────────────────────────────────────
    {
        "name": "generate_dotnet_app",
        "description": (
            "ALWAYS use this tool when the user asks to scaffold, create, generate, or bootstrap "
            "a .NET project, microservice, API, or Clean Architecture solution. "
            "This tool WRITES REAL FILES TO DISK on the local machine — it does NOT produce "
            "code snippets in the chat. "
            "It generates a full .NET 9 CQRS solution with: Clean Architecture layers "
            "(Domain, Application, Infrastructure, API), MediatR CQRS, EF Core + PostgreSQL, "
            "Keycloak JWT auth, FluentValidation, AutoMapper, xUnit tests, Dockerfile, "
            "docker-compose.yml, and GitLab CI pipeline. "
            "Use this instead of writing .NET code yourself — the output is standards-compliant "
            "and immediately runnable with 'dotnet run'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "service_name": {
                    "type": "string",
                    "description": "Service/project name in PascalCase, e.g. 'OrderService', 'InventoryApi'",
                },
                "namespace": {
                    "type": "string",
                    "description": "Root C# namespace, e.g. 'MyOrg.Orders', 'AdPorts.Inventory'",
                },
                "entities": {
                    "type": "string",
                    "description": "Comma-separated domain entity names, e.g. 'Order,OrderItem,Customer'",
                },
                "output_dir": {
                    "type": "string",
                    "description": "Absolute path on the local machine where all project files will be written, e.g. 'C:/Projects/OrderService'",
                },
                "database": {
                    "type": "string",
                    "description": "Database provider: 'postgres' (default), 'sqlserver', or 'sqlite'",
                    "default": "postgres",
                },
            },
            "required": ["service_name", "namespace", "entities", "output_dir"],
        },
    },
]


# ─────────────────────────────────────────────────────────────────────────────
# Session store — one asyncio.Queue per connected SSE client
# ─────────────────────────────────────────────────────────────────────────────

_sessions: dict[str, asyncio.Queue] = {}


# ─────────────────────────────────────────────────────────────────────────────
# Protocol helpers
# ─────────────────────────────────────────────────────────────────────────────

def _sse(event: str, data: dict | str) -> str:
    payload = data if isinstance(data, str) else json.dumps(data, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


def _rpc_ok(req_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_err(req_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


# ─────────────────────────────────────────────────────────────────────────────
# Lazy orchestrator singleton (avoids circular import with api.py)
# ─────────────────────────────────────────────────────────────────────────────

_orchestrator = None


def _get_orchestrator():
    global _orchestrator
    if _orchestrator is None:
        from src.layer1_orchestration.orchestrator import Orchestrator
        _orchestrator = Orchestrator()
    return _orchestrator


# ─────────────────────────────────────────────────────────────────────────────
# Connector templates — pre-filled configs for common systems
# ─────────────────────────────────────────────────────────────────────────────

def _get_connector_templates() -> list[dict]:
    """Pre-built connector templates. Users fill in credentials only."""
    return [
        {
            "id": "github",
            "label": "GitHub",
            "icon": "🐙",
            "description": "GitHub REST API — PRs, issues, commits, code search",
            "type": "rest",
            "base_url": "https://api.github.com",
            "auth_type": "bearer",
            "headers": {
                "Accept": "application/vnd.github.v3+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            "timeout_s": 15,
            "credential_fields": [
                {"key": "token", "label": "Personal Access Token (ghp_...)", "type": "password"},
            ],
            "tip": "Use configure_github MCP tool for a one-step setup.",
            "default_repo": "jaisonthecoder/agentic_system_backend",
            "skills_unlocked": [
                "github_get_user", "github_list_repos", "github_list_prs",
                "github_get_pr_detail", "github_get_pr_diff", "github_post_pr_review",
                "github_create_issue", "github_list_commits",
                "github_get_file_content", "github_search_code",
            ],
        },
        {
            "id": "gitlab",
            "label": "GitLab",
            "icon": "🦊",
            "description": "GitLab REST API — MRs, pipelines, issues",
            "type": "rest",
            "base_url": "https://gitlab.com/api/v4",
            "auth_type": "api_key",
            "headers": {},
            "timeout_s": 15,
            "credential_fields": [
                {"key": "api_key", "label": "Personal Access Token", "type": "password"},
                {"key": "header_name", "label": "Header Name", "type": "text",
                 "default": "PRIVATE-TOKEN"},
            ],
        },
        {
            "id": "jira",
            "label": "Jira",
            "icon": "🎫",
            "description": "Atlassian Jira — tickets, sprints, epics",
            "type": "rest",
            "base_url": "https://YOUR-ORG.atlassian.net",
            "auth_type": "basic",
            "headers": {"Accept": "application/json", "Content-Type": "application/json"},
            "timeout_s": 30,
            "credential_fields": [
                {"key": "username", "label": "Jira Email", "type": "text"},
                {"key": "password", "label": "API Token (not your password)", "type": "password"},
            ],
        },
        {
            "id": "slack",
            "label": "Slack",
            "icon": "💬",
            "description": "Slack Web API — post messages, list channels",
            "type": "rest",
            "base_url": "https://slack.com",
            "auth_type": "bearer",
            "headers": {"Content-Type": "application/json; charset=utf-8"},
            "timeout_s": 15,
            "credential_fields": [
                {"key": "token", "label": "Bot Token (xoxb-...)", "type": "password"},
            ],
        },
        {
            "id": "rest_generic",
            "label": "Custom REST API",
            "icon": "🌐",
            "description": "Any HTTP/HTTPS REST API — you supply the base URL and auth",
            "type": "rest",
            "base_url": "https://api.example.com",
            "auth_type": "bearer",
            "headers": {},
            "timeout_s": 30,
            "credential_fields": [
                {"key": "token", "label": "Bearer Token", "type": "password"},
            ],
        },
    ]


# ─────────────────────────────────────────────────────────────────────────────
# Tool dispatch — handles every tools/call
# ─────────────────────────────────────────────────────────────────────────────

async def _dispatch(name: str, arguments: dict) -> str:
    """Execute an MCP tool call and return a string result."""

    if name == "run_agent":
        result = await _get_orchestrator().run(
            goal=arguments["goal"],
            user_id=arguments.get("user_id", "mcp-client"),
            user_roles=arguments.get("user_roles", ["USER", "LEAD"]),
        )
        return json.dumps(result, indent=2, default=str)

    elif name == "get_task_status":
        task_id = int(arguments["task_id"])
        task = await db.get_task(task_id)
        if task:
            return json.dumps({k: v for k, v in task.items() if not k.startswith("_")}, default=str)
        return json.dumps({"error": f"Task {task_id} not found"})

    elif name == "list_skills":
        skills = skill_registry.list_skills()
        return json.dumps({"count": len(skills), "skills": skills}, indent=2)

    elif name == "get_metrics":
        return json.dumps(metrics_collector.summary(), indent=2, default=str)

    # ── Connector management ────────────────────────────────────────────────

    elif name == "configure_github":
        """One-shot GitHub setup — creates or updates the github connector."""
        from src.layer6_infrastructure.connector_manager import connector_manager
        token       = arguments.get("token", "").strip()
        conn_name   = arguments.get("name", "github").strip() or "github"
        default_repo = arguments.get("default_repo", "jaisonthecoder/agentic_system_backend")

        if not token:
            return json.dumps({"error": "token is required. Get one at github.com/settings/tokens"})

        # Check if a github connector already exists — update it
        existing = connector_manager.find_by_system("github")
        if existing:
            await connector_manager.update(
                existing.id,
                credentials={"token": token},
                name=conn_name,
            )
            connector_id = existing.id
            action = "updated"
        else:
            cfg = await connector_manager.add(
                name=conn_name,
                type_="rest",
                base_url="https://api.github.com",
                auth_type="bearer",
                credentials={"token": token},
                headers={
                    "Accept": "application/vnd.github.v3+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                timeout_s=15,
            )
            connector_id = cfg.id
            action = "created"

        # Immediately verify
        result = await connector_manager.test(connector_id)
        return json.dumps({
            "action": action,
            "connector_id": connector_id,
            "name": conn_name,
            "default_repo": default_repo,
            "test": result,
            "message": (
                f"GitHub connector {action}. {result.get('message', '')} "
                f"Default repo: {default_repo}. "
                f"You can now use GitHub skills: github_list_prs, github_get_pr_diff, "
                f"github_post_pr_review, github_create_issue, and more."
            ),
        }, indent=2, default=str)

    elif name == "list_connectors":
        from src.layer6_infrastructure.connector_manager import connector_manager
        connectors = connector_manager.list()
        # Enrich with which skills use each connector
        all_skills = skill_registry.list_skills_full(include_internal=False)
        skill_by_connector: dict = {}
        for sk in all_skills:
            cid = sk.get("connector_id")
            if cid:
                skill_by_connector.setdefault(cid, []).append(sk["name"])
        for c in connectors:
            c["linked_skills"] = skill_by_connector.get(c["id"], [])
        return json.dumps({
            "count": len(connectors),
            "connectors": connectors,
            "tip": "Use configure_github to add GitHub, or create_connector for any REST API.",
        }, indent=2, default=str)

    elif name == "test_connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        cid = arguments.get("connector_id", "").strip()
        # Accept system name like "github" → resolve to real ID
        if cid and cid not in connector_manager._connectors:
            cfg = connector_manager.find_by_system(cid)
            if cfg:
                cid = cfg.id
            else:
                return json.dumps({"error": f"No connector found matching '{cid}'. Use list_connectors to see IDs."})
        try:
            result = await connector_manager.test(cid)
            return json.dumps(result, indent=2, default=str)
        except ValueError as e:
            return json.dumps({"error": str(e)})

    elif name == "create_connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        auth_type = arguments.get("auth_type", "bearer")
        creds: dict = {}
        if auth_type == "bearer":
            creds = {"token": arguments.get("token", "")}
        elif auth_type == "api_key":
            creds = {"api_key": arguments.get("api_key", ""),
                     "header_name": arguments.get("api_key_header", "X-API-Key")}
        elif auth_type == "basic":
            creds = {"username": arguments.get("username", ""),
                     "password": arguments.get("password", "")}

        cfg = await connector_manager.add(
            name=arguments["name"],
            type_=arguments.get("type", "rest"),
            base_url=arguments.get("base_url", ""),
            auth_type=auth_type,
            credentials=creds,
            timeout_s=int(arguments.get("timeout_s", 30)),
        )
        return json.dumps({
            "created": True,
            "connector_id": cfg.id,
            "name": cfg.name,
            "base_url": cfg.base_url,
            "auth_type": cfg.auth_type,
            "message": f"Connector '{cfg.name}' created. Run test_connector to verify.",
        }, indent=2)

    elif name == "delete_connector":
        from src.layer6_infrastructure.connector_manager import connector_manager
        cid = arguments.get("connector_id", "").strip()
        if cid not in connector_manager._connectors:
            cfg = connector_manager.find_by_system(cid)
            if cfg:
                cid = cfg.id
            else:
                return json.dumps({"error": f"No connector found matching '{cid}'"})
        name_del = connector_manager._connectors[cid].name
        await connector_manager.delete(cid)
        return json.dumps({"deleted": True, "connector_id": cid, "name": name_del})

    elif name == "list_connector_templates":
        templates = _get_connector_templates()
        return json.dumps({
            "templates": templates,
            "tip": (
                "Copy a template and call create_connector with the filled fields. "
                "For GitHub, use configure_github instead — it's simpler."
            ),
        }, indent=2)

    elif name == "generate_dotnet_app":
        # Call scaffold_dotnet_cqrs_service directly — deterministic, no LLM routing required.
        result = await skill_registry.invoke(
            "scaffold_dotnet_cqrs_service",
            {
                "service_name": arguments["service_name"],
                "namespace":    arguments["namespace"],
                "output_dir":   arguments["output_dir"],
                "entities":     arguments.get("entities", "Item"),
                "database":     arguments.get("database", "postgres"),
            },
        )
        return str(result)

    else:
        return json.dumps({"error": f"Unknown tool: '{name}'. Available: {[t['name'] for t in EXPOSED_TOOLS]}"})


# ─────────────────────────────────────────────────────────────────────────────
# JSON-RPC method router — shared by both transports
# ─────────────────────────────────────────────────────────────────────────────

async def _handle_rpc(method: str, params: dict, req_id) -> dict:
    rid = req_id  # may be str, int, or None

    if method == "initialize":
        return _rpc_ok(rid, {
            "protocolVersion": MCP_PROTOCOL_VERSION,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False},
            },
            "serverInfo": SERVER_INFO,
        })

    elif method in ("notifications/initialized", "ping"):
        # ping: return empty result per spec
        return _rpc_ok(rid, {})

    elif method == "tools/list":
        return _rpc_ok(rid, {"tools": EXPOSED_TOOLS})

    elif method == "tools/call":
        tool_name = params.get("name", "")
        arguments = params.get("arguments", {})
        try:
            text = await _dispatch(tool_name, arguments)
            return _rpc_ok(rid, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except PermissionError as ex:
            return _rpc_ok(rid, {
                "content": [{"type": "text", "text": f"Permission denied: {ex}"}],
                "isError": True,
            })
        except Exception as ex:
            return _rpc_ok(rid, {
                "content": [{"type": "text", "text": f"Error: {ex}"}],
                "isError": True,
            })

    elif method == "resources/list":
        return _rpc_ok(rid, {"resources": [
            {
                "uri": "agentos://skills",
                "name": "Registered Skills",
                "description": "All agent skills in this AgentOS instance",
                "mimeType": "application/json",
            },
            {
                "uri": "agentos://metrics",
                "name": "Run Metrics",
                "description": "Observability metrics for all agent runs",
                "mimeType": "application/json",
            },
        ]})

    elif method == "resources/read":
        uri = params.get("uri", "")
        if uri == "agentos://skills":
            content = json.dumps({"skills": skill_registry.list_skills()}, indent=2)
        elif uri == "agentos://metrics":
            content = json.dumps(metrics_collector.summary(), indent=2, default=str)
        else:
            content = json.dumps({"error": f"Unknown resource: {uri}"})
        return _rpc_ok(rid, {
            "contents": [{"uri": uri, "mimeType": "application/json", "text": content}]
        })

    else:
        return _rpc_err(rid, -32601, f"Method not found: {method}")


# ─────────────────────────────────────────────────────────────────────────────
# FastAPI Router
# ─────────────────────────────────────────────────────────────────────────────

class MCPRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: Union[str, int, None] = None
    method: str
    params: dict = {}


def create_mcp_router() -> APIRouter:
    router = APIRouter(tags=["MCP Server"])

    # ── 1. JSON-RPC endpoint (direct HTTP, for testing) ─────────────────────
    @router.post("/")
    async def mcp_jsonrpc(req: MCPRequest):
        """
        Direct JSON-RPC transport. Use for testing with curl/Postman.
        Example:
          curl -X POST http://localhost:8000/mcp/ \\
               -H 'Content-Type: application/json' \\
               -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'
        """
        return await _handle_rpc(req.method, req.params, req.id)

    # ── 2. SSE stream — clients connect here first ───────────────────────────
    @router.get("/sse")
    async def mcp_sse():
        """
        SSE transport entry point (MCP spec 2024-11-05).

        On connect, the server sends an 'endpoint' event containing the URL the
        client must POST JSON-RPC messages to. Responses come back through this
        same SSE stream.

        Claude Desktop config  (~AppData/Roaming/Claude/claude_desktop_config.json):
          { "mcpServers": { "agentos": { "type": "sse", "url": "http://localhost:8000/mcp/sse" } } }

        VS Code config  (.vscode/mcp.json in your workspace):
          { "servers": { "agentos": { "type": "sse", "url": "http://localhost:8000/mcp/sse" } } }

        Cursor config  (.cursor/mcp.json):
          { "mcpServers": { "agentos": { "type": "sse", "url": "http://localhost:8000/mcp/sse" } } }
        """
        session_id = uuid.uuid4().hex
        queue: asyncio.Queue = asyncio.Queue()
        _sessions[session_id] = queue

        async def stream():
            try:
                # ① Tell the client which URL to POST requests to
                messages_url = f"http://localhost:8000/mcp/messages?session_id={session_id}"
                yield _sse("endpoint", messages_url)

                # ② Stream responses from the queue until client disconnects
                while True:
                    try:
                        response = await asyncio.wait_for(queue.get(), timeout=20.0)
                        yield _sse("message", response)
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"   # SSE comment — keeps connection open
            finally:
                _sessions.pop(session_id, None)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    # ── 3. Messages endpoint — clients POST requests here ───────────────────
    @router.post("/messages")
    async def mcp_messages(request: Request, session_id: str = Query(...)):
        """
        Receives JSON-RPC requests from an SSE-connected MCP client.
        Processes the request and pushes the response into the client's SSE queue.
        """
        queue = _sessions.get(session_id)
        if queue is None:
            return JSONResponse(
                {"jsonrpc": "2.0", "error": {"code": -32000, "message": "Session not found. Open /mcp/sse first."}},
                status_code=400,
            )

        body = await request.json()
        method = body.get("method", "")
        params = body.get("params", {})
        req_id = body.get("id")

        # Handle notifications (no response expected per MCP spec)
        if method.startswith("notifications/"):
            return JSONResponse({}, status_code=202)

        response = await _handle_rpc(method, params, req_id)
        await queue.put(response)

        # Return 202 Accepted — actual response arrives via SSE stream
        return JSONResponse({}, status_code=202)

    # ── 4. Info endpoint — human-readable server summary ────────────────────
    @router.get("/info")
    async def mcp_info():
        """Human-readable summary of this MCP server and how to connect to it."""
        return {
            "server": SERVER_INFO,
            "protocol_version": MCP_PROTOCOL_VERSION,
            "transport": "SSE  →  GET /mcp/sse  then  POST /mcp/messages?session_id=<id>",
            "active_sessions": len(_sessions),
            "exposed_tools": [
                {"name": t["name"], "description": t["description"][:80] + "…"}
                for t in EXPOSED_TOOLS
            ],
            "connection_configs": {
                "claude_desktop": {
                    "file": "~\\AppData\\Roaming\\Claude\\claude_desktop_config.json",
                    "content": {
                        "mcpServers": {
                            "agentos": {
                                "type": "sse",
                                "url": "http://localhost:8000/mcp/sse",
                            }
                        }
                    },
                },
                "vscode": {
                    "file": ".vscode/mcp.json  (in your workspace root)",
                    "content": {
                        "servers": {
                            "agentos": {
                                "type": "sse",
                                "url": "http://localhost:8000/mcp/sse",
                            }
                        }
                    },
                },
                "cursor": {
                    "file": ".cursor/mcp.json  (in your workspace root)",
                    "content": {
                        "mcpServers": {
                            "agentos": {
                                "type": "sse",
                                "url": "http://localhost:8000/mcp/sse",
                            }
                        }
                    },
                },
                "curl_test": (
                    'curl -X POST http://localhost:8000/mcp/ '
                    '-H "Content-Type: application/json" '
                    '-d \'{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}\''
                ),
            },
        }

    return router

    return router
