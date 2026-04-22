"""
layer0_interface/cli.py

Layer 0: CLI entry point for scripted pipelines and local development.
Stateless — just translates CLI args into orchestrator calls.

Usage:
    python -m src.layer0_interface.cli run "Review PR #42 in myorg/api"
    python -m src.layer0_interface.cli chat
    python -m src.layer0_interface.cli skills
"""
import asyncio
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer1_orchestration.orchestrator import Orchestrator
from src.layer3_skills.registry import skill_registry


async def cmd_run(goal: str, user_id: str = "cli-user"):
    orchestrator = Orchestrator()
    result = await orchestrator.run(goal=goal, user_id=user_id, user_roles=["USER", "LEAD"])
    print(f"\n{'─'*60}")
    print(f"  ✅ Result:\n")
    print(f"  {result['result']}")
    print(f"{'─'*60}")


async def cmd_chat():
    """Interactive assistant mode."""
    orchestrator = Orchestrator()
    session_id = None
    print("\n  💬 Chat mode (type 'exit' to quit)\n")
    while True:
        user_input = input("  You: ").strip()
        if user_input.lower() in ("exit", "quit"):
            break
        result = await orchestrator.run(
            goal=user_input, user_id="cli-user",
            session_id=session_id
        )
        session_id = result["session_id"]
        print(f"\n  Agent: {result['result']}\n")


def cmd_skills():
    tools = skill_registry.as_tools()
    print(f"\n  📦 Registered Skills ({len(tools)}):\n")
    for t in tools:
        print(f"  • {t['name']:30s} — {t['description']}")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print("Usage: python -m src.layer0_interface.cli [run <goal> | chat | skills]")
        sys.exit(1)

    cmd = args[0]
    if cmd == "run":
        goal = " ".join(args[1:]) if len(args) > 1 else "Hello, what can you do?"
        asyncio.run(cmd_run(goal))
    elif cmd == "chat":
        asyncio.run(cmd_chat())
    elif cmd == "skills":
        cmd_skills()
    else:
        print(f"Unknown command: {cmd}")
