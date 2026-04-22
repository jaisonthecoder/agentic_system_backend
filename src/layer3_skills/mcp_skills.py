"""
layer3_skills/mcp_skills.py

MCP → Skill Bridge — Layer 3
─────────────────────────────
Discovers tools from all connected MCP servers and registers them into
the skill_registry so agents can use them exactly like built-in skills.

This is the ONLY file that touches both Layer 3 (skills) and Layer 6 (MCP).
No agent code changes needed — MCP tools just appear as extra skills.

How to add a new MCP server:
  Option A — .env config (recommended):
    MCP_SERVERS='[{"name":"filesystem","transport":"stdio","command":"npx","args":["-y","@modelcontextprotocol/server-filesystem","/tmp"]}]'

  Option B — code (instant, for dev):
    from src.layer6_infrastructure.mcp_client import mcp_client, MCPServerConfig
    await mcp_client.connect_server(MCPServerConfig(name="myserver", command="npx", args=[...]))
    await register_mcp_tools()

  Option C — API call:
    POST /api/v1/mcp/connect  { "name": "filesystem", "transport": "stdio", "command": "npx", ... }
"""
from __future__ import annotations
import os
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer3_skills.registry import skill_registry, SkillDefinition
from src.layer6_infrastructure.mcp_client import mcp_client, MCPTool, MCPServerConfig


# ─────────────────────────────────────────────────────────────────────────────
# Bridge: MCP Tool → Skill
# ─────────────────────────────────────────────────────────────────────────────

def _make_skill_from_mcp_tool(tool: MCPTool) -> SkillDefinition:
    """
    Converts an MCPTool into a SkillDefinition that the skill_registry understands.

    The skill name is namespaced: mcp__<server>__<tool>
    e.g.  mcp__filesystem__read_file
          mcp__github__create_pull_request
          mcp__postgres__query
          mcp__brave-search__web_search_brave
    """
    skill_name = f"mcp__{tool.server_name}__{tool.name}"

    # Build the JSON schema in the format skill_registry expects
    schema = {
        "name": skill_name,
        "description": f"[MCP:{tool.server_name}] {tool.description}",
        "input_schema": tool.input_schema or {
            "type": "object",
            "properties": {},
            "required": [],
        },
    }

    # The actual function that the agent's agentic loop will call
    async def _invoke(**kwargs) -> str:
        return await mcp_client.call(tool.server_name, tool.name, kwargs)

    # Give it a readable name for debugging
    _invoke.__name__ = skill_name
    _invoke.__doc__ = tool.description

    return SkillDefinition(
        name=skill_name,
        description=f"[MCP:{tool.server_name}] {tool.description}",
        fn=_invoke,
        schema=schema,
        version="mcp-1.0",
    )


async def register_mcp_tools() -> list[str]:
    """
    Called once at startup (from api.py / main.py).
    Discovers all tools from connected MCP servers and registers them
    into the skill_registry — agents see them as normal skills.
    Returns list of registered skill names.
    """
    registered = []
    for tool in mcp_client.all_tools():
        skill_def = _make_skill_from_mcp_tool(tool)
        skill_registry.register(skill_def)
        registered.append(skill_def.name)
        print(f"  ✅ MCP skill registered: {skill_def.name}")
    return registered


async def connect_and_register(config: MCPServerConfig) -> list[str]:
    """
    Connect a single MCP server on demand and register its tools.
    Called from the /api/v1/mcp/connect endpoint (Layer 0).
    """
    success = await mcp_client.connect_server(config)
    if not success:
        return []
    # Find tools from this specific server and register them
    registered = []
    conn = mcp_client._connections.get(config.name)
    if conn and conn.is_connected:
        for tool in conn.tools:
            skill_def = _make_skill_from_mcp_tool(tool)
            skill_registry.register(skill_def)
            registered.append(skill_def.name)
    return registered


def list_mcp_skills() -> list[dict]:
    """Return all currently registered MCP-backed skills with their server info."""
    return [
        {
            "skill_name": name,
            "server": name.split("__")[1] if name.startswith("mcp__") else "unknown",
            "tool": name.split("__")[2] if name.startswith("mcp__") else name,
            "description": skill_registry.get(name).description,
        }
        for name in skill_registry.list_skills()
        if name.startswith("mcp__")
    ]
