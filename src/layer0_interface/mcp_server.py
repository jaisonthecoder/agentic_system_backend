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
    {
        "name": "generate_dotnet_app",
        "description": (
            "Generate a complete production-ready .NET 8 Clean Architecture application. "
            "Creates Domain, Application, Infrastructure, API layers + tests, Dockerfile, CI/CD."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string", "description": "Name of the .NET application, e.g. 'OrderService'"},
                "entities": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Domain entity names, e.g. ['Order', 'Product', 'Customer']",
                },
                "features": {
                    "type": "string",
                    "description": "Extra features, e.g. 'JWT auth, Hangfire background jobs, multi-tenancy'",
                    "default": "JWT auth, EF Core, Serilog",
                },
                "output_dir": {"type": "string", "description": "Absolute path to write generated files"},
            },
            "required": ["app_name", "entities", "output_dir"],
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

    elif name == "generate_dotnet_app":
        entities = ", ".join(arguments["entities"])
        features = arguments.get("features", "JWT auth, EF Core, Serilog")
        goal = (
            f"Create a production .NET 8 app named '{arguments['app_name']}' "
            f"using Clean Architecture. Entities: {entities}. "
            f"Features: {features}. "
            f"Write all files to: {arguments['output_dir']}"
        )
        result = await _get_orchestrator().run(
            goal=goal,
            user_id="mcp-client",
            user_roles=["USER", "LEAD"],
        )
        return json.dumps(result, indent=2, default=str)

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
