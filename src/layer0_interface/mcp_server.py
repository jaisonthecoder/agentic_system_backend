"""
layer0_interface/mcp_server.py

Expose THIS Agentic System AS an MCP Server — Layer 0
───────────────────────────────────────────────────────
This makes the Agentic System itself a first-class MCP server,
so ANY MCP-compatible client (Claude Desktop, Cursor, VS Code Copilot,
other AI agents) can call it as a tool — no HTTP client needed.

Exposed MCP tools:
  run_agent         → POST /api/v1/run equivalent
  list_skills       → lists all registered skills
  get_metrics       → observability summary
  run_pipeline      → run a specific named pipeline
  get_task_status   → check a background task

Mount in api.py:
  from src.layer0_interface.mcp_server import create_mcp_router
  app.include_router(create_mcp_router(), prefix="/mcp")

Claude Desktop config (claude_desktop_config.json):
  {
    "mcpServers": {
      "agentos": {
        "url": "http://localhost:8000/mcp/sse",
        "type": "sse"
      }
    }
  }

VS Code / Cursor config (.vscode/mcp.json):
  {
    "servers": {
      "agentos": {
        "type": "sse",
        "url": "http://localhost:8000/mcp/sse"
      }
    }
  }
"""
from __future__ import annotations
import json
import uuid
import asyncio
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Any, Union

from src.layer1_orchestration.orchestrator import Orchestrator
from src.layer3_skills.registry import skill_registry
from src.layer5_observability.tracer import metrics_collector


# ─────────────────────────────────────────────────────────────────────────────
# MCP Protocol Helpers
# ─────────────────────────────────────────────────────────────────────────────

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "agentos", "version": "1.0.0"}

# The tools this Agentic System exposes to other MCP clients
EXPOSED_TOOLS = [
    {
        "name": "run_agent",
        "description": "Run an AI agent with a plain-English goal. The system decomposes the goal, "
                       "selects the right agent type, executes skills, and returns the result.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "Plain-English description of what to accomplish"},
                "user_id": {"type": "string", "description": "User ID for auth and audit trail", "default": "mcp-client"},
                "user_roles": {"type": "array", "items": {"type": "string"}, "default": ["USER"]},
            },
            "required": ["goal"],
        },
    },
    {
        "name": "list_skills",
        "description": "List all registered skills available to agents in this system.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "get_metrics",
        "description": "Get observability metrics: run count, success rate, average latency, total cost.",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "generate_dotnet_app",
        "description": "Generate a complete production-ready .NET Clean Architecture application from requirements. "
                       "Creates all source files, tests, Dockerfile, and CI/CD pipeline.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "app_name": {"type": "string", "description": "Name of the .NET application"},
                "entities": {"type": "array", "items": {"type": "string"}, "description": "Domain entity names"},
                "features": {"type": "string", "description": "Additional features (e.g. JWT auth, Hangfire, multi-tenancy)"},
                "output_dir": {"type": "string", "description": "Directory to write files to"},
            },
            "required": ["app_name", "entities", "output_dir"],
        },
    },
]


def _sse_event(data: dict) -> str:
    """Format a dict as an SSE data line."""
    return f"data: {json.dumps(data)}\n\n"


def _rpc_response(req_id: str, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: str, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


# ─────────────────────────────────────────────────────────────────────────────
# Tool Dispatch
# ─────────────────────────────────────────────────────────────────────────────

async def _dispatch_tool(name: str, arguments: dict) -> str:
    """Route an incoming MCP tool call to the appropriate handler."""
    orchestrator = Orchestrator()

    if name == "run_agent":
        result = await orchestrator.run(
            goal=arguments["goal"],
            user_id=arguments.get("user_id", "mcp-client"),
            user_roles=arguments.get("user_roles", ["USER"]),
        )
        return json.dumps(result, indent=2)

    elif name == "list_skills":
        skills = skill_registry.list_skills()
        return json.dumps({"skills": skills, "count": len(skills)}, indent=2)

    elif name == "get_metrics":
        summary = metrics_collector.summary()
        return json.dumps(summary, indent=2)

    elif name == "generate_dotnet_app":
        entities = ", ".join(arguments["entities"])
        features = arguments.get("features", "JWT auth, EF Core, Serilog")
        goal = (
            f"Create a production .NET 8 app named {arguments['app_name']} "
            f"with Clean Architecture. Entities: {entities}. "
            f"Features: {features}. "
            f"Output to {arguments['output_dir']}"
        )
        result = await orchestrator.run(
            goal=goal,
            user_id="mcp-client",
            user_roles=["architect"],
        )
        return json.dumps(result, indent=2)

    else:
        return json.dumps({"error": f"Unknown tool: {name}"})


# ─────────────────────────────────────────────────────────────────────────────
# MCP Router (mounted at /mcp in api.py)
# ─────────────────────────────────────────────────────────────────────────────

class MCPRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: Union[str, int, None] = None
    method: str
    params: dict = {}


def create_mcp_router() -> APIRouter:
    router = APIRouter(tags=["MCP Server"])

    @router.post("/")
    async def mcp_endpoint(req: MCPRequest):
        """
        Standard MCP JSON-RPC endpoint.
        Handles: initialize, tools/list, tools/call, resources/list
        """
        rid = str(req.id) if req.id is not None else "0"

        # ── initialize ───────────────────────────────────────────────────────
        if req.method == "initialize":
            return _rpc_response(rid, {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}, "resources": {}},
                "serverInfo": SERVER_INFO,
            })

        # ── notifications/initialized ────────────────────────────────────────
        elif req.method == "notifications/initialized":
            return {}

        # ── tools/list ───────────────────────────────────────────────────────
        elif req.method == "tools/list":
            return _rpc_response(rid, {"tools": EXPOSED_TOOLS})

        # ── tools/call ───────────────────────────────────────────────────────
        elif req.method == "tools/call":
            tool_name = req.params.get("name", "")
            arguments = req.params.get("arguments", {})
            try:
                result_text = await _dispatch_tool(tool_name, arguments)
                return _rpc_response(rid, {
                    "content": [{"type": "text", "text": result_text}],
                    "isError": False,
                })
            except Exception as ex:
                return _rpc_response(rid, {
                    "content": [{"type": "text", "text": f"Error: {ex}"}],
                    "isError": True,
                })

        # ── resources/list ───────────────────────────────────────────────────
        elif req.method == "resources/list":
            return _rpc_response(rid, {"resources": [
                {
                    "uri": "agentos://skills",
                    "name": "Registered Skills",
                    "description": "List of all agent skills available in this system",
                    "mimeType": "application/json",
                },
                {
                    "uri": "agentos://metrics",
                    "name": "Run Metrics",
                    "description": "Observability metrics for all agent runs",
                    "mimeType": "application/json",
                },
            ]})

        # ── resources/read ───────────────────────────────────────────────────
        elif req.method == "resources/read":
            uri = req.params.get("uri", "")
            if uri == "agentos://skills":
                content = json.dumps({"skills": skill_registry.list_skills()}, indent=2)
            elif uri == "agentos://metrics":
                content = json.dumps(metrics_collector.summary(), indent=2)
            else:
                content = f"Unknown resource: {uri}"
            return _rpc_response(rid, {"contents": [{"uri": uri, "mimeType": "application/json", "text": content}]})

        else:
            return _rpc_error(rid, -32601, f"Method not found: {req.method}")

    @router.get("/sse")
    async def mcp_sse():
        """
        SSE transport endpoint — for Claude Desktop, VS Code, and Cursor.
        Clients connect here to use this system as an MCP server.
        Config example (claude_desktop_config.json):
          { "mcpServers": { "agentos": { "url": "http://localhost:8000/mcp/sse", "type": "sse" } } }
        """
        async def event_stream():
            # Send server capabilities on connect
            yield _sse_event({
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {
                    "serverInfo": SERVER_INFO,
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}, "resources": {}},
                    "tools": EXPOSED_TOOLS,
                }
            })
            # Keep alive
            while True:
                yield ": keep-alive\n\n"
                await asyncio.sleep(15)

        return StreamingResponse(event_stream(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @router.get("/info")
    async def mcp_info():
        """Human-readable info about this MCP server."""
        return {
            "server": SERVER_INFO,
            "protocol_version": MCP_PROTOCOL_VERSION,
            "exposed_tools": [t["name"] for t in EXPOSED_TOOLS],
            "client_configs": {
                "claude_desktop": {
                    "mcpServers": {
                        "agentos": {"url": "http://localhost:8000/mcp/sse", "type": "sse"}
                    }
                },
                "vscode_cursor": {
                    "servers": {
                        "agentos": {"type": "sse", "url": "http://localhost:8000/mcp/sse"}
                    }
                },
            },
        }

    return router
