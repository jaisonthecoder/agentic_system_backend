# Layered Agentic System — Full Reference Implementation

A complete, production-grade implementation of the 7-layer agentic AI architecture.
Works with **Claude, GPT-4, Gemini**, and any OpenAI-compatible model.

## Architecture

```
Layer 0  →  Developer Interface     (REST API, CLI, Webhooks)
Layer 1  →  Orchestration Engine    (Planner, Router, Context, Feedback)
Layer 2  →  Agent Runtime           (Autonomous, Assistant, Pipeline, Event-driven)
Layer 3  →  Skills & Tools          (Built-ins, Custom, Connectors, Marketplace)
Layer 4  →  Hook System             (Pre, Mid, Post, Error lifecycle hooks)
Layer 5  →  Observability           (Traces, Metrics, Policy Engine, Eval Harness)
Layer 6  →  Infrastructure          (LLM Providers, Vector Store, Cache, Storage)
```

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Set environment variables
cp config/.env.example config/.env
# Edit config/.env with your API keys

# 3. Run the demo
python main.py

# 4. Or hit the REST API
uvicorn src.layer0_interface.api:app --reload
# POST http://localhost:8000/api/v1/run
```

## Use Case: Code Review Agent

The demo implements a **Code Review Pipeline** that:
1. Receives a GitHub PR URL via REST API (Layer 0)
2. Orchestrator decomposes into: fetch diff → analyse → write review → post comment (Layer 1)
3. Routes to Autonomous agent (Layer 2)
4. Uses GitHub skill + LLM summarisation skill (Layer 3)
5. Pre-hook checks auth; Post-hook logs to audit trail (Layer 4)
6. Emits OpenTelemetry traces + cost metrics (Layer 5)
7. Calls Claude via provider abstraction, caches results in Redis (Layer 6)

## Project Structure

```
agentic-system/
├── main.py                          # Entry point / demo runner
├── config/
│   ├── .env.example
│   └── settings.py                  # Centralised config
├── src/
│   ├── layer0_interface/
│   │   ├── api.py                   # FastAPI REST entry surface
│   │   ├── cli.py                   # CLI interface
│   │   └── webhook.py               # Webhook listener
│   ├── layer1_orchestration/
│   │   ├── orchestrator.py          # Main engine
│   │   ├── planner.py               # Goal decomposition
│   │   ├── router.py                # Task → agent routing
│   │   ├── context_manager.py       # Memory & state
│   │   └── feedback_loop.py         # Reflection & retry
│   ├── layer2_agents/
│   │   ├── base_agent.py            # Abstract base
│   │   ├── autonomous_agent.py
│   │   ├── assistant_agent.py
│   │   ├── pipeline_agent.py
│   │   └── event_driven_agent.py
│   ├── layer3_skills/
│   │   ├── registry.py              # Skill registry & decorator
│   │   ├── builtin_skills.py        # File I/O, search, exec
│   │   ├── custom_skills.py         # GitHub, Jira connectors
│   │   └── marketplace.py           # Versioned plugin loader
│   ├── layer4_hooks/
│   │   ├── hook_engine.py           # Hook dispatcher
│   │   ├── pre_hooks.py             # Auth, rate-limit, guard
│   │   ├── mid_hooks.py             # Enrich, cache, intercept
│   │   ├── post_hooks.py            # Audit log, notify
│   │   └── error_hooks.py           # Retry, DLQ, fallback
│   ├── layer5_observability/
│   │   ├── tracer.py                # OpenTelemetry setup
│   │   ├── metrics.py               # Latency, cost, tokens
│   │   ├── policy_engine.py         # PII, cost caps, safety
│   │   └── eval_harness.py          # Regression & benchmarks
│   └── layer6_infrastructure/
│       ├── llm_provider.py          # Pluggable LLM (Claude/GPT/OSS)
│       ├── vector_store.py          # RAG / embeddings
│       ├── cache.py                 # Redis hot cache
│       └── storage.py              # Postgres + Blob
└── tests/
    ├── test_layer1_orchestration.py
    ├── test_layer3_skills.py
    └── test_layer4_hooks.py
```
