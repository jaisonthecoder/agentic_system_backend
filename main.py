"""
main.py — Demo runner for the full 7-layer Agentic System.

Demonstrates:
  1. Code Review pipeline (the primary use case)
  2. Fan-out concurrent goals
  3. Event-driven agent trigger
  4. Observability metrics summary
"""
import asyncio
import sys, os
import warnings
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ── Bootstrap: import skill modules so @skill decorators run ─────────────────
from src.layer3_skills import builtin_skills, custom_skills, dotnet_skills   # noqa: F401

# ── MCP: connect servers + register their tools as skills ────────────────────
from src.layer6_infrastructure.mcp_client import mcp_client
from src.layer3_skills.mcp_skills import register_mcp_tools


async def demo_code_review():
    """
    Full end-to-end demo: PR review via all 7 layers.

    Flow:
      Layer 0  → REST/CLI receives the goal
      Layer 1  → Planner decomposes → Router picks AutonomousAgent
      Layer 2  → AutonomousAgent runs agentic loop
      Layer 3  → Uses github_get_pr + summarise_text skills
      Layer 4  → Pre-hook (auth + policy) → Post-hook (audit + slack)
      Layer 5  → Traces emitted, metrics collected
      Layer 6  → LLM called via provider abstraction
    """
    from src.layer1_orchestration.orchestrator import Orchestrator
    orch = Orchestrator()

    print("\n" + "█"*60)
    print("  DEMO 1: Autonomous Code Review Agent")
    print("█"*60)

    result = await orch.run(
        goal=(
            "Review GitHub PR #42 in repo 'acme/api-service'. "
            "Fetch the PR details, analyse the code changes, identify any issues, "
            "and write a professional code review comment with a verdict."
        ),
        user_id="alice",
        user_roles=["USER", "LEAD"],
        use_feedback_loop=False,
    )

    print(f"\n  📋 Final Review:\n{'─'*60}")
    print(f"  {result['result']}")
    print(f"{'─'*60}")
    return result


async def demo_pipeline():
    """Pipeline agent: fetch PR → summarise → create Jira ticket."""
    from src.layer2_agents.base_agent import PipelineAgent, PipelineStep
    from src.layer4_hooks.hook_engine import AgentContext

    print("\n" + "█"*60)
    print("  DEMO 2: Pipeline Agent (Fetch → Summarise → Ticket)")
    print("█"*60)

    steps = [
        PipelineStep(
            name="fetch_pr",
            skill_name="github_get_pr",
            arguments_template={"repo": "acme/api-service", "pr_number": 42},
            depends_on=[],
        ),
        PipelineStep(
            name="summarise",
            skill_name="summarise_text",
            arguments_template={"text": "{steps.fetch_pr}", "max_points": 4},
            depends_on=["fetch_pr"],
        ),
        PipelineStep(
            name="create_ticket",
            skill_name="jira_create_ticket",
            arguments_template={
                "project_key": "REVIEW",
                "summary": "Code review completed for PR #42",
                "description": "{steps.summarise}",
                "issue_type": "Task",
            },
            depends_on=["summarise"],
        ),
    ]

    agent = PipelineAgent(agent_id="code-review", steps=steps)
    result = await agent.run(
        input_data={"task": "PR review pipeline"},
        user_id="bob",
        user_roles=["USER", "LEAD"],
    )
    print(f"\n  📦 Pipeline Results:")
    for step_name, step_result in result.items():
        print(f"    • {step_name}: {str(step_result)[:80]}…")
    return result


async def demo_fan_out():
    """Fan-out: run 3 goals concurrently via the orchestrator."""
    from src.layer1_orchestration.orchestrator import Orchestrator

    print("\n" + "█"*60)
    print("  DEMO 3: Fan-out (3 concurrent agent goals)")
    print("█"*60)

    orch = Orchestrator()
    goals = [
        "Search for 'Python async programming' and summarise the key concepts",
        "Summarise: FastAPI is a modern Python web framework for building APIs. It uses async/await.",
        "Execute Python code: print(sum(range(1, 101))) and explain the result",
    ]

    results = await orch.fan_out(goals, user_id="system")
    print(f"\n  🌐 Fan-out Results ({len(results)} goals):")
    for i, r in enumerate(results):
        if "error" in r:
            print(f"    {i+1}. ERROR: {r['error']}")
        else:
            preview = str(r.get('result', ''))[:80]
            print(f"    {i+1}. [{r.get('agent_type','?')}] {preview}…")
    return results


async def demo_event_driven():
    """Event-driven agent triggered by a simulated PR webhook."""
    from src.layer2_agents.base_agent import EventDrivenAgent, EventTrigger

    print("\n" + "█"*60)
    print("  DEMO 4: Event-Driven Agent (PR webhook trigger)")
    print("█"*60)

    agent = EventDrivenAgent(
        agent_id="pr-monitor",
        triggers=[EventTrigger(event_type="pr_opened")],
        handler_prompt=(
            "You are a PR monitoring agent. When a PR is opened, "
            "check if it needs urgent attention and decide what action to take."
        ),
    )

    event = {
        "type": "pr_opened",
        "pr_number": 99,
        "title": "hotfix: fix null pointer in payment service",
        "author": "charlie",
        "labels": ["hotfix", "critical"],
    }

    print(f"  ⚡ Incoming event: {event['type']} — '{event['title']}'")
    result = await agent.run(
        input_data={"event": event, "task": f"Handle PR event: {event}"},
        user_id="system",
        user_roles=["SYSTEM"],
    )
    print(f"\n  ⚡ Event handler response: {str(result)[:200]}")
    return result


async def show_metrics():
    """Print collected observability metrics."""
    from src.layer5_observability.tracer import metrics_collector

    print("\n" + "█"*60)
    print("  OBSERVABILITY: Run Metrics Summary (Layer 5)")
    print("█"*60)
    summary = metrics_collector.summary()
    if summary:
        for k, v in summary.items():
            if isinstance(v, float):
                print(f"  • {k:30s}: {v:.4f}")
            else:
                print(f"  • {k:30s}: {v}")
    else:
        print("  No metrics collected yet.")


async def main():
    print("\n" + "="*60)
    print("  🚀 AGENTIC SYSTEM — 7-LAYER ARCHITECTURE DEMO")
    print("="*60)
    print("  Provider:", end=" ")
    from src.layer6_infrastructure.llm_provider import get_llm_provider
    p = get_llm_provider()
    print(p.provider_name)

    # ── MCP: connect servers and register their tools as skills ───────────
    print("\n  🔌 Connecting MCP servers...")
    await mcp_client.connect_all()
    mcp_registered = await register_mcp_tools()
    if mcp_registered:
        print(f"  ✅ MCP skills registered: {mcp_registered}")

    from src.layer3_skills.registry import skill_registry
    print(f"  Skills:  {len(skill_registry.list_skills())} registered (including MCP)")
    print(f"  Skills:  {skill_registry.list_skills()}")

    # Run demos sequentially
    await demo_code_review()
    await demo_pipeline()
    await demo_fan_out()
    await demo_event_driven()
    await show_metrics()

    print("\n" + "="*60)
    print("  ✅ All demos complete!")
    print("  To run the REST API:  uvicorn src.layer0_interface.api:app --reload")
    print("  To run tests:         python tests/test_all_layers.py")
    print("  To use CLI:           python -m src.layer0_interface.cli chat")
    print("="*60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
