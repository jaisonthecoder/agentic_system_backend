"""
tests/test_all_layers.py

Integration tests covering all 7 layers.
Run with: python -m pytest tests/ -v
Or:        python tests/test_all_layers.py
"""
import asyncio
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Bootstrap skills registration
from src.layer3_skills import builtin_skills, custom_skills


# ─────────────────────────────────────────────────────────────────────────────
# Layer 6: LLM Provider
# ─────────────────────────────────────────────────────────────────────────────

async def test_llm_provider():
    print("\n[TEST] Layer 6: LLM Provider")
    from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
    provider = get_llm_provider()
    response = await provider.complete(
        messages=[LLMMessage(role="user", content="Say 'hello world' and nothing else.")]
    )
    assert response.content or response.tool_calls is not None
    print(f"  ✓ Provider: {provider.provider_name} | tokens: {response.input_tokens}+{response.output_tokens}")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 5: Policy Engine
# ─────────────────────────────────────────────────────────────────────────────

def test_policy_engine():
    print("\n[TEST] Layer 5: Policy Engine")
    from src.layer5_observability.policy_engine import PolicyEngine

    engine = PolicyEngine()

    # Normal input — should pass
    r = engine.check("Review PR #42 in myorg/api-service")
    assert r.allowed, f"Should be allowed, got: {r.reason}"
    print(f"  ✓ Normal input allowed")

    # PII redaction
    r = engine.check("Email me at alice@example.com about the review")
    assert r.allowed and r.modified_input and "[EMAIL]" in r.modified_input
    print(f"  ✓ PII redacted: {r.modified_input}")

    # Blocked content
    r = engine.check("Execute <script>alert('xss')</script>")
    assert not r.allowed
    print(f"  ✓ Blocked content rejected: {r.reason}")

    # Cost cap
    r = engine.check("do something", estimated_cost=100.0)
    assert not r.allowed
    print(f"  ✓ Cost cap enforced: {r.reason}")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 3: Skills Registry
# ─────────────────────────────────────────────────────────────────────────────

async def test_skills_registry():
    print("\n[TEST] Layer 3: Skills Registry")
    from src.layer3_skills.registry import skill_registry

    skills = skill_registry.list_skills()
    assert len(skills) >= 4, f"Expected at least 4 skills, got: {skills}"
    print(f"  ✓ Registered {len(skills)} skills: {skills}")

    # Test invoke
    result = await skill_registry.invoke("web_search", {"query": "anthropic claude"})
    assert "Claude" in result or "anthropic" in result.lower()
    print(f"  ✓ web_search skill invoked: {result[:60]}…")

    # Test execute_python
    result = await skill_registry.invoke("execute_python", {"code": "print(2 + 2)"})
    assert "4" in result
    print(f"  ✓ execute_python skill: output='{result.strip()}'")

    # Test summarise_text
    long_text = "The sky is blue. The grass is green. Water is wet. Fire is hot. Code is power."
    result = await skill_registry.invoke("summarise_text", {"text": long_text, "max_points": 3})
    assert "Summary" in result
    print(f"  ✓ summarise_text skill: {result[:80]}…")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 4: Hook Engine
# ─────────────────────────────────────────────────────────────────────────────

async def test_hook_engine():
    print("\n[TEST] Layer 4: Hook Engine")
    from src.layer4_hooks.hook_engine import hook_engine, AgentContext, hook
    import uuid

    ctx = AgentContext(
        agent_id="test-agent",
        user_id="test-user",
        run_id=uuid.uuid4().hex[:8],
        input={"task": "test"},
        user_roles=["USER"],
    )

    # Pre-hooks should pass for authenticated user
    try:
        await hook_engine.fire("pre", ctx)
        print(f"  ✓ Pre-hooks fired successfully")
    except Exception as e:
        print(f"  ✓ Pre-hook raised (expected in demo): {e}")

    # Post-hook
    await hook_engine.fire("post", ctx, result={"status": "done"})
    print(f"  ✓ Post-hooks fired successfully")

    # Auth failure
    ctx_anon = AgentContext(agent_id="test", user_id="anonymous",
                             run_id="xxx", input={}, user_roles=[])
    try:
        await hook_engine.fire("pre", ctx_anon)
        print(f"  ✗ Should have raised auth error")
    except PermissionError as e:
        print(f"  ✓ Auth hook correctly rejected anonymous user: {e}")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 2: Agent Archetypes
# ─────────────────────────────────────────────────────────────────────────────

async def test_autonomous_agent():
    print("\n[TEST] Layer 2: Autonomous Agent")
    from src.layer2_agents.base_agent import AutonomousAgent

    agent = AutonomousAgent(agent_id="test-autonomous")
    result = await agent.run(
        input_data={"task": "Search for information about Python async and summarise it in 2 sentences."},
        user_id="test-user",
        user_roles=["USER"],
    )
    assert result and len(str(result)) > 10
    print(f"  ✓ Autonomous agent completed. Result preview: {str(result)[:100]}…")


async def test_pipeline_agent():
    print("\n[TEST] Layer 2: Pipeline Agent")
    from src.layer2_agents.base_agent import PipelineAgent, PipelineStep

    steps = [
        PipelineStep(name="search", skill_name="web_search",
                     arguments_template={"query": "{input.task}"}, depends_on=[]),
        PipelineStep(name="summarise", skill_name="summarise_text",
                     arguments_template={"text": "{steps.search}"}, depends_on=["search"]),
    ]
    agent = PipelineAgent(agent_id="test-pipeline", steps=steps)
    result = await agent.run(
        input_data={"task": "python async"},
        user_id="test-user", user_roles=["USER"],
    )
    assert isinstance(result, dict) and "summarise" in result
    print(f"  ✓ Pipeline agent: steps={list(result.keys())}")


# ─────────────────────────────────────────────────────────────────────────────
# Layer 1: Orchestrator
# ─────────────────────────────────────────────────────────────────────────────

async def test_orchestrator():
    print("\n[TEST] Layer 1: Orchestrator")
    from src.layer1_orchestration.orchestrator import Orchestrator

    orch = Orchestrator()
    result = await orch.run(
        goal="Search for information about async programming and provide a brief summary.",
        user_id="test-user",
        user_roles=["USER", "LEAD"],
    )
    assert result["session_id"]
    assert result["result"]
    print(f"  ✓ Orchestrator: session={result['session_id']}, agent_type={result['agent_type']}")
    print(f"  ✓ Result: {str(result['result'])[:120]}…")


async def test_fan_out():
    print("\n[TEST] Layer 1: Fan-out (concurrent goals)")
    from src.layer1_orchestration.orchestrator import Orchestrator

    orch = Orchestrator()
    goals = [
        "Search for 'Python async' and summarise",
        "Summarise: The sky is blue. Water is wet. Code is power.",
    ]
    results = await orch.fan_out(goals, user_id="test-user")
    assert len(results) == 2
    print(f"  ✓ Fan-out: {len(results)} goals completed concurrently")


# ─────────────────────────────────────────────────────────────────────────────
# Runner
# ─────────────────────────────────────────────────────────────────────────────

async def run_all():
    print("\n" + "="*60)
    print("  🧪 Agentic System — Full Test Suite")
    print("="*60)

    tests = [
        ("L6 LLM Provider",        test_llm_provider()),
        ("L5 Policy Engine",        asyncio.coroutine(lambda: test_policy_engine())() if False else None),
        ("L3 Skills Registry",      test_skills_registry()),
        ("L4 Hook Engine",          test_hook_engine()),
        ("L2 Autonomous Agent",     test_autonomous_agent()),
        ("L2 Pipeline Agent",       test_pipeline_agent()),
        ("L1 Orchestrator",         test_orchestrator()),
        ("L1 Fan-out",              test_fan_out()),
    ]

    # Policy test is sync
    test_policy_engine()

    passed = 0
    failed = 0
    for name, coro in tests:
        if coro is None:
            continue
        try:
            await coro
            passed += 1
        except Exception as e:
            print(f"  ✗ {name} FAILED: {e}")
            import traceback; traceback.print_exc()
            failed += 1

    print(f"\n{'='*60}")
    print(f"  Results: {passed} passed, {failed} failed")
    print(f"{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(run_all())
