"""
layer6_infrastructure/mcp_client.py

MCP (Model Context Protocol) Client — Layer 6 Infrastructure
──────────────────────────────────────────────────────────────
MCP is an open standard by Anthropic that lets any AI app connect to external
tools/data sources through a unified protocol — like a "USB-C for AI tools".

This module provides:
  1. MCPServerConnection  — connects to any MCP server (stdio or SSE/HTTP)
  2. MCPClientManager     — manages multiple MCP server connections
  3. mcp_client           — singleton, auto-connects configured servers

Where it fits in the 7-layer architecture:
  Layer 6 (Infrastructure) owns external connections.
  Layer 3 (Skills) bridges MCP tools → skill_registry (see mcp_skills.py).

Supported MCP transports:
  - stdio  → local process servers (e.g. npx @modelcontextprotocol/server-filesystem)
  - http   → remote SSE servers    (e.g. https://api.github.com/mcp)
  - ws     → WebSocket servers

Public MCP servers you can plug in immediately:
  - @modelcontextprotocol/server-filesystem  (read/write files)
  - @modelcontextprotocol/server-github      (repos, PRs, issues)
  - @modelcontextprotocol/server-postgres    (SQL queries)
  - @modelcontextprotocol/server-slack       (messages, channels)
  - @modelcontextprotocol/server-puppeteer   (browser automation)
  - @modelcontextprotocol/server-brave-search (web search)
"""
from __future__ import annotations
import asyncio
import json
import os
import sys
import uuid
import subprocess
from dataclasses import dataclass, field
from typing import Any
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


# ─────────────────────────────────────────────────────────────────────────────
# Data Models
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class MCPTool:
    """A tool exposed by an MCP server — maps 1:1 to a skill in Layer 3."""
    name: str
    description: str
    input_schema: dict          # JSON Schema for arguments
    server_name: str            # which MCP server owns this tool
    server_id: str              # connection id

    def to_skill_schema(self) -> dict:
        """Convert to the Anthropic/OpenAI tool schema format used by skill_registry."""
        return {
            "name": f"mcp__{self.server_name}__{self.name}",   # namespaced to avoid collisions
            "description": f"[MCP:{self.server_name}] {self.description}",
            "input_schema": self.input_schema,
        }


@dataclass
class MCPResource:
    """A data resource exposed by an MCP server (e.g. a file, DB table, API endpoint)."""
    uri: str
    name: str
    description: str
    mime_type: str = "text/plain"
    server_name: str = ""


@dataclass
class MCPServerConfig:
    """
    Configuration for one MCP server connection.
    Add entries to config/settings.py (mcp_servers list) or pass directly.
    """
    name: str                           # friendly name, e.g. "filesystem"
    transport: str = "stdio"            # "stdio" | "http" | "ws"

    # stdio transport — runs a local process
    command: str = ""                   # e.g. "npx"
    args: list[str] = field(default_factory=list)   # e.g. ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"]
    env: dict[str, str] = field(default_factory=dict)

    # http/ws transport — connects to remote server
    url: str = ""                       # e.g. "https://mcp.github.com/sse"
    headers: dict[str, str] = field(default_factory=dict)


# ─────────────────────────────────────────────────────────────────────────────
# MCP JSON-RPC Protocol Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _rpc_request(method: str, params: dict | None = None) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": uuid.uuid4().hex[:8],
        "method": method,
        "params": params or {},
    }


def _rpc_notification(method: str, params: dict | None = None) -> dict:
    return {"jsonrpc": "2.0", "method": method, "params": params or {}}


# ─────────────────────────────────────────────────────────────────────────────
# MCP Server Connection — stdio transport
# ─────────────────────────────────────────────────────────────────────────────

class MCPStdioConnection:
    """
    Manages a persistent subprocess MCP server over stdin/stdout.
    This is the standard way to use local MCP servers like filesystem, postgres, etc.

    Protocol flow:
      1. Start subprocess (e.g. `npx @modelcontextprotocol/server-filesystem /tmp`)
      2. Send initialize request
      3. List tools (returned as MCPTool objects)
      4. Call tools via tools/call
    """

    def __init__(self, config: MCPServerConfig):
        self.config = config
        self.name = config.name
        self._proc: asyncio.subprocess.Process | None = None
        self._tools: list[MCPTool] = []
        self._resources: list[MCPResource] = []
        self._connected = False
        self._pending: dict[str, asyncio.Future] = {}
        self._reader_task: asyncio.Task | None = None

    async def connect(self) -> bool:
        """Start the MCP server process and perform handshake."""
        try:
            env = {**os.environ, **self.config.env}
            self._proc = await asyncio.create_subprocess_exec(
                self.config.command, *self.config.args,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env=env,
            )
            self._reader_task = asyncio.create_task(self._read_loop())

            # Handshake: initialize
            init_resp = await self._send({
                "jsonrpc": "2.0", "id": "init",
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}, "resources": {}},
                    "clientInfo": {"name": "AgentOS", "version": "1.0.0"},
                },
            })

            # Notify initialized
            await self._notify({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}})

            # Discover tools
            tools_resp = await self._send(_rpc_request("tools/list"))
            for t in tools_resp.get("result", {}).get("tools", []):
                self._tools.append(MCPTool(
                    name=t["name"],
                    description=t.get("description", ""),
                    input_schema=t.get("inputSchema", {}),
                    server_name=self.name,
                    server_id=self.name,
                ))

            self._connected = True
            print(f"  🔌 MCP [{self.name}] connected — {len(self._tools)} tools available")
            return True

        except FileNotFoundError:
            print(f"  ⚠️  MCP [{self.name}] command not found: {self.config.command} {' '.join(self.config.args)}")
            print(f"      Install with: npm install -g @modelcontextprotocol/server-{self.name}")
            return False
        except Exception as ex:
            print(f"  ⚠️  MCP [{self.name}] connection failed: {ex}")
            return False

    async def call_tool(self, tool_name: str, arguments: dict) -> str:
        """Invoke an MCP tool and return the result as a string."""
        if not self._connected:
            return f"Error: MCP server '{self.name}' is not connected."
        try:
            resp = await self._send(_rpc_request("tools/call", {
                "name": tool_name,
                "arguments": arguments,
            }))
            result = resp.get("result", {})
            content = result.get("content", [])
            # MCP returns content as list of {type, text} objects
            parts = [c.get("text", "") for c in content if c.get("type") == "text"]
            return "\n".join(parts) if parts else json.dumps(result)
        except Exception as ex:
            return f"Error calling MCP tool '{tool_name}': {ex}"

    async def list_resources(self) -> list[MCPResource]:
        """List all data resources exposed by this MCP server."""
        if not self._connected:
            return []
        try:
            resp = await self._send(_rpc_request("resources/list"))
            resources = []
            for r in resp.get("result", {}).get("resources", []):
                resources.append(MCPResource(
                    uri=r["uri"], name=r.get("name", ""), description=r.get("description", ""),
                    mime_type=r.get("mimeType", "text/plain"), server_name=self.name,
                ))
            return resources
        except Exception:
            return []

    async def read_resource(self, uri: str) -> str:
        """Read the content of a specific resource."""
        if not self._connected:
            return ""
        resp = await self._send(_rpc_request("resources/read", {"uri": uri}))
        contents = resp.get("result", {}).get("contents", [])
        return "\n".join(c.get("text", "") for c in contents)

    @property
    def tools(self) -> list[MCPTool]:
        return self._tools

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def disconnect(self):
        if self._reader_task:
            self._reader_task.cancel()
        if self._proc:
            self._proc.terminate()
            await self._proc.wait()
        self._connected = False

    # ── Internal wire protocol ───────────────────────────────────────────────

    async def _send(self, message: dict, timeout: float = 30.0) -> dict:
        """Send a JSON-RPC message and wait for the response."""
        msg_id = message.get("id")
        future: asyncio.Future = asyncio.get_event_loop().create_future()
        if msg_id:
            self._pending[str(msg_id)] = future

        line = json.dumps(message) + "\n"
        self._proc.stdin.write(line.encode())
        await self._proc.stdin.drain()

        if msg_id:
            return await asyncio.wait_for(future, timeout=timeout)
        return {}

    async def _notify(self, message: dict):
        """Send a JSON-RPC notification (no response expected)."""
        line = json.dumps(message) + "\n"
        self._proc.stdin.write(line.encode())
        await self._proc.stdin.drain()

    async def _read_loop(self):
        """Continuously read responses from the MCP server process."""
        while True:
            try:
                line = await self._proc.stdout.readline()
                if not line:
                    break
                data = json.loads(line.decode().strip())
                msg_id = str(data.get("id", ""))
                if msg_id and msg_id in self._pending:
                    self._pending.pop(msg_id).set_result(data)
            except (json.JSONDecodeError, asyncio.CancelledError):
                break
            except Exception:
                continue


# ─────────────────────────────────────────────────────────────────────────────
# MCP HTTP/SSE Connection — remote servers
# ─────────────────────────────────────────────────────────────────────────────

class MCPHttpConnection:
    """
    Connects to a remote MCP server via HTTP+SSE (Server-Sent Events).
    Used for cloud-hosted MCP servers like GitHub's official MCP endpoint.
    """

    def __init__(self, config: MCPServerConfig):
        self.config = config
        self.name = config.name
        self._tools: list[MCPTool] = []
        self._connected = False

    async def connect(self) -> bool:
        """Fetch tool list from the remote MCP server."""
        try:
            import httpx
            async with httpx.AsyncClient(headers=self.config.headers, timeout=15) as client:
                resp = await client.post(f"{self.config.url}/tools/list", json=_rpc_request("tools/list"))
                data = resp.json()
                for t in data.get("result", {}).get("tools", []):
                    self._tools.append(MCPTool(
                        name=t["name"], description=t.get("description", ""),
                        input_schema=t.get("inputSchema", {}),
                        server_name=self.name, server_id=self.name,
                    ))
            self._connected = True
            print(f"  🔌 MCP [{self.name}] (HTTP) connected — {len(self._tools)} tools")
            return True
        except Exception as ex:
            print(f"  ⚠️  MCP [{self.name}] HTTP connection failed: {ex}")
            return False

    async def call_tool(self, tool_name: str, arguments: dict) -> str:
        try:
            import httpx
            async with httpx.AsyncClient(headers=self.config.headers, timeout=30) as client:
                resp = await client.post(f"{self.config.url}/tools/call",
                    json=_rpc_request("tools/call", {"name": tool_name, "arguments": arguments}))
                result = resp.json().get("result", {})
                parts = [c.get("text", "") for c in result.get("content", []) if c.get("type") == "text"]
                return "\n".join(parts) if parts else json.dumps(result)
        except Exception as ex:
            return f"Error: {ex}"

    @property
    def tools(self) -> list[MCPTool]:
        return self._tools

    @property
    def is_connected(self) -> bool:
        return self._connected

    async def disconnect(self):
        self._connected = False


# ─────────────────────────────────────────────────────────────────────────────
# MCP Client Manager — manages all connections
# ─────────────────────────────────────────────────────────────────────────────

class MCPClientManager:
    """
    Central manager for all MCP server connections.
    Registered tools from all servers flow into Layer 3 (skill_registry)
    via mcp_skills.py, making them available to every agent automatically.

    Usage:
        await mcp_client.connect_all()
        tools = mcp_client.all_tools()         # MCPTool list
        result = await mcp_client.call("filesystem", "read_file", {"path": "/tmp/x"})
    """

    def __init__(self):
        self._connections: dict[str, MCPStdioConnection | MCPHttpConnection] = {}
        self._configs: list[MCPServerConfig] = []

    def add_server(self, config: MCPServerConfig):
        """Register an MCP server configuration."""
        self._configs.append(config)

    async def connect_all(self):
        """Connect to all configured MCP servers concurrently."""
        tasks = []
        for cfg in self._configs:
            conn = MCPStdioConnection(cfg) if cfg.transport == "stdio" else MCPHttpConnection(cfg)
            self._connections[cfg.name] = conn
            tasks.append(conn.connect())
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def connect_server(self, config: MCPServerConfig) -> bool:
        """Connect a single MCP server on demand."""
        conn = MCPStdioConnection(config) if config.transport == "stdio" else MCPHttpConnection(config)
        self._connections[config.name] = conn
        return await conn.connect()

    def all_tools(self) -> list[MCPTool]:
        """Return all tools from all connected MCP servers."""
        tools = []
        for conn in self._connections.values():
            if conn.is_connected:
                tools.extend(conn.tools)
        return tools

    async def call(self, server_name: str, tool_name: str, arguments: dict) -> str:
        """Call a tool on a specific MCP server."""
        conn = self._connections.get(server_name)
        if not conn:
            return f"Error: MCP server '{server_name}' not found. Connected: {list(self._connections.keys())}"
        return await conn.call_tool(tool_name, arguments)

    async def call_by_namespaced_name(self, namespaced_name: str, arguments: dict) -> str:
        """
        Call a tool using its namespaced skill name.
        Format: mcp__<server_name>__<tool_name>
        This is how the skill_registry dispatches MCP tool calls.
        """
        parts = namespaced_name.split("__", 2)
        if len(parts) != 3 or parts[0] != "mcp":
            return f"Error: invalid MCP tool name format: {namespaced_name}"
        _, server_name, tool_name = parts
        return await self.call(server_name, tool_name, arguments)

    def server_status(self) -> dict:
        return {
            name: {
                "connected": conn.is_connected,
                "tools": len(conn.tools),
                "tool_names": [t.name for t in conn.tools],
            }
            for name, conn in self._connections.items()
        }

    async def disconnect_all(self):
        for conn in self._connections.values():
            await conn.disconnect()


# ─────────────────────────────────────────────────────────────────────────────
# Singleton + Pre-configured Servers
# ─────────────────────────────────────────────────────────────────────────────

mcp_client = MCPClientManager()

# ── Pre-configure well-known MCP servers based on .env settings ──────────────
# Each is optional — only added when its prerequisite token/setting is present.
# npx availability is checked at connect() time; missing installs print a
# one-line hint and skip silently — they never crash startup.

# Filesystem — only if MCP_FILESYSTEM_ROOT is explicitly set in .env
_fs_root = os.environ.get("MCP_FILESYSTEM_ROOT", "").strip()
if _fs_root:
    mcp_client.add_server(MCPServerConfig(
        name="filesystem",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-filesystem", _fs_root],
    ))

# GitHub — connects if GITHUB_TOKEN is set
if settings.github_token:
    mcp_client.add_server(MCPServerConfig(
        name="github",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-github"],
        env={"GITHUB_PERSONAL_ACCESS_TOKEN": settings.github_token},
    ))

# Brave Search — connects if BRAVE_API_KEY is set
if settings.brave_api_key:
    mcp_client.add_server(MCPServerConfig(
        name="brave-search",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-brave-search"],
        env={"BRAVE_API_KEY": settings.brave_api_key},
    ))

# Postgres — connects if POSTGRES_URL is set and not default
if settings.postgres_url and "user:pass" not in settings.postgres_url:
    mcp_client.add_server(MCPServerConfig(
        name="postgres",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-postgres", settings.postgres_url],
    ))

# Slack — connects if SLACK_BOT_TOKEN is set
if settings.slack_bot_token:
    mcp_client.add_server(MCPServerConfig(
        name="slack",
        transport="stdio",
        command="npx",
        args=["-y", "@modelcontextprotocol/server-slack"],
        env={"SLACK_BOT_TOKEN": settings.slack_bot_token},
    ))
