"""
layer0_interface/api.py  —  Layer 0: Stateless REST API

Run:  uvicorn src.layer0_interface.api:app --reload --host 0.0.0.0 --port 8000
Docs: http://localhost:8000/docs
"""
from __future__ import annotations
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.openapi.docs import get_swagger_ui_html, get_redoc_html
from pydantic import BaseModel, Field
from typing import Any
import uuid, json, asyncio, time
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

# Bootstrap skill registration (order matters — connector skills after builtin)
from src.layer3_skills import builtin_skills, custom_skills, dotnet_skills  # noqa
from src.layer3_skills.adports import github_connector_skills              # noqa  ← 10 connector-aware GitHub skills

from src.layer1_orchestration.orchestrator import Orchestrator
from src.layer5_observability.tracer import metrics_collector
from src.layer3_skills.registry import skill_registry

# MCP integration
from src.layer6_infrastructure.mcp_client import mcp_client, MCPServerConfig
from src.layer3_skills.mcp_skills import register_mcp_tools, connect_and_register, list_mcp_skills
from src.layer0_interface.mcp_server import create_mcp_router

# Persistence stores
from src.layer6_infrastructure.cache import cache
from config.settings import settings
from src.layer6_infrastructure.db import db

# Skill Store + Connector Manager + Builder
from src.layer3_skills.skill_store import skill_store
from src.layer6_infrastructure.connector_manager import connector_manager
from src.layer3_skills.skill_builder import skill_builder

# Agent Store
from src.layer2_agents.agent_store import agent_registry

# Phase 1 — AI Portal project pipeline
from src.layer1_orchestration.document_intelligence import document_intelligence
from src.layer1_orchestration.workflow_engine import workflow_engine, PIPELINE_STAGES
from src.layer1_orchestration.intent_schema import ARCHITECTURAL_PATTERNS
from src.layer6_infrastructure.artifact_store import artifact_store


async def _startup():
    """Connect Redis, Postgres, MCP servers; bootstrap skill store and connectors."""
    # 1. Persistence
    print("\n[*] Connecting persistence stores...")
    await cache.connect()
    await db.connect()

    # 2. Reload durable tasks from Postgres into in-memory store
    if db.available:
        existing = await db.list_tasks(limit=500)
        for t in reversed(existing):
            _tasks.append(dict(t))
        if existing:
            global _task_id
            _task_id = max(t["id"] for t in existing)
        print(f"   {len(existing)} task(s) restored from Postgres")

    # 3. Skill Store — restore dynamic skills and connectors
    print("\n[*] Bootstrapping Skill Store...")
    await connector_manager.bootstrap()
    await skill_store.bootstrap()

    # 4. Agent Registry — load stored agents from Postgres, insert seeds if empty
    print("\n[*] Bootstrapping Agent Registry...")
    await agent_registry.bootstrap()

    # 4. MCP
    print("\n[*] Connecting MCP servers...")
    await mcp_client.connect_all()
    registered = await register_mcp_tools()
    print(f"   {len(registered)} MCP skills registered")


async def _shutdown():
    await mcp_client.disconnect_all()
    await cache.disconnect()
    await db.disconnect()


app = FastAPI(
    title="AgentOS API",
    version="1.0.0",
    on_startup=[_startup],
    on_shutdown=[_shutdown],
    docs_url=None,   # disable default (uses blocked CDN)
    redoc_url=None,  # disable default (uses blocked CDN)
)

# ── Custom docs using unpkg CDN (fallback from jsdelivr) ─────────────────────
_SWAGGER_JS  = "https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js"
_SWAGGER_CSS = "https://unpkg.com/swagger-ui-dist@5/swagger-ui.css"
_REDOC_JS    = "https://unpkg.com/redoc@latest/bundles/redoc.standalone.js"

@app.get("/docs", include_in_schema=False)
async def custom_swagger_ui():
    return get_swagger_ui_html(
        openapi_url="/openapi.json",
        title="AgentOS API",
        swagger_js_url=_SWAGGER_JS,
        swagger_css_url=_SWAGGER_CSS,
    )

@app.get("/redoc", include_in_schema=False)
async def custom_redoc():
    return get_redoc_html(
        openapi_url="/openapi.json",
        title="AgentOS API",
        redoc_js_url=_REDOC_JS,
    )

# Mount this system as an MCP server (so Claude Desktop / Cursor can call it)
app.include_router(create_mcp_router(), prefix="/mcp")

# ── CORS: allow UI (any origin in dev) to call this API ──────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

orchestrator = Orchestrator()

# ── In-memory task store (replace with Postgres in production) ───────────────
_tasks: list[dict] = []
_task_id = 0


# ════════════════════════════════════════════════════════════
# MODELS
# ════════════════════════════════════════════════════════════

class RunRequest(BaseModel):
    goal: str
    user_id: str = "ui-user"
    user_roles: list[str] = ["USER", "LEAD"]
    session_id: str | None = None
    use_feedback_loop: bool = False

class RunResponse(BaseModel):
    session_id: str
    goal: str
    agent_type: str
    steps: int
    result: Any
    eval_score: float | None

class TaskCreate(BaseModel):
    goal: str
    agent_type: str = "auto"
    schedule: str = "now"
    user_id: str = "ui-user"

class WebhookPayload(BaseModel):
    event_type: str
    payload: dict
    source: str = "external"


# ════════════════════════════════════════════════════════════
# HEALTH
# ════════════════════════════════════════════════════════════

@app.get("/health")
async def health():
    mcp_status = mcp_client.server_status()
    from src.layer6_infrastructure.llm_provider import get_llm_provider
    _llm = get_llm_provider()
    return {
        "status": "ok",
        "service": "AgentOS",
        "llm_provider": _llm.provider_name,
        "llm_model": settings.llm_model,
        "skills": len(skill_registry.list_skills()),
        "mcp_skills": len([s for s in skill_registry.list_skills() if s.startswith("mcp__")]),
        "mcp_servers": mcp_status,
        "tasks": len(_tasks),
        "redis": "ok" if cache.available else "offline",
        "postgres": "ok" if db.available else "offline",
    }


# ════════════════════════════════════════════════════════════
# LLM CONFIG — read & switch provider/model at runtime
# ════════════════════════════════════════════════════════════

# Known models per provider (shown as quick-pick options in the UI)
_PROVIDER_MODELS = {
    "gemini":    ["gemini-2.0-flash", "gemini-2.0-flash-lite", "gemini-2.5-pro-preview-05-06", "gemini-1.5-pro", "gemini-1.5-flash"],
    "anthropic": ["claude-opus-4-5", "claude-sonnet-4-5", "claude-haiku-3-5"],
    "openai":    ["gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1-mini"],
    "ollama":    ["llama3", "mistral", "phi3", "gemma2", "deepseek-r1"],
}

class LLMConfigUpdate(BaseModel):
    provider: str
    model: str

@app.get("/api/v1/config/llm")
async def get_llm_config():
    """Return current LLM provider + model and available options."""
    return {
        "provider": settings.llm_provider,
        "model":    settings.llm_model,
        "available_providers": list(_PROVIDER_MODELS.keys()),
        "models_by_provider":  _PROVIDER_MODELS,
        "api_keys_set": {
            "gemini":    bool(settings.gemini_api_key and settings.gemini_api_key not in ("", "AIza-your-key-here")),
            "anthropic": bool(settings.anthropic_api_key and settings.anthropic_api_key not in ("", "demo-key", "sk-ant-your-key-here")),
            "openai":    bool(settings.openai_api_key and settings.openai_api_key not in ("", "sk-your-key-here")),
            "ollama":    True,   # local — no key needed
        },
    }

@app.post("/api/v1/config/llm")
async def set_llm_config(req: LLMConfigUpdate):
    """Switch the active LLM provider and model at runtime (no restart needed)."""
    allowed = list(_PROVIDER_MODELS.keys())
    if req.provider not in allowed:
        raise HTTPException(400, f"Unknown provider '{req.provider}'. Choose from: {allowed}")

    # Mutate settings in-place — affects all subsequent LLM calls immediately
    settings.llm_provider = req.provider
    settings.llm_model    = req.model

    from src.layer6_infrastructure.llm_provider import get_llm_provider
    _llm = get_llm_provider()
    return {
        "switched": True,
        "provider": _llm.provider_name,
        "model":    settings.llm_model,
        "note":     "Active for this server session. To persist, update LLM_PROVIDER and LLM_MODEL in config/.env",
    }


# ════════════════════════════════════════════════════════════
# MCP MANAGEMENT ENDPOINTS
# ════════════════════════════════════════════════════════════

class MCPConnectRequest(BaseModel):
    name: str
    transport: str = "stdio"
    command: str = "npx"
    args: list[str] = []
    env: dict = {}
    url: str = ""
    headers: dict = {}


@app.post("/api/v1/mcp/connect")
async def mcp_connect(req: MCPConnectRequest):
    """Connect a new MCP server on demand and register its tools."""
    config = MCPServerConfig(
        name=req.name, transport=req.transport,
        command=req.command, args=req.args, env=req.env,
        url=req.url, headers=req.headers,
    )
    registered = await connect_and_register(config)
    return {"server": req.name, "skills_registered": registered, "count": len(registered)}


@app.get("/api/v1/mcp/servers")
async def mcp_servers():
    """List all MCP server connections and their status."""
    return mcp_client.server_status()


@app.get("/api/v1/mcp/skills")
async def mcp_skills_list():
    """List all skills that are backed by MCP servers."""
    return {"mcp_skills": list_mcp_skills(), "count": len(list_mcp_skills())}


@app.get("/api/v1/mcp/config")
async def mcp_client_config(host: str = "localhost", port: int = 8000):
    """
    Phase 4: Auto-generate IDE config snippets for connecting to this MCP server.
    Returns ready-to-paste configs for VS Code, Cursor, Claude Desktop.

    Usage: GET /api/v1/mcp/config?host=localhost&port=8000
    """
    sse_url = f"http://{host}:{port}/mcp/sse"
    return {
        "sse_url": sse_url,
        "vscode_mcp_json": {
            "file": ".vscode/mcp.json",
            "content": {"servers": {"agentos": {"type": "sse", "url": sse_url}}},
        },
        "cursor_mcp_json": {
            "file": ".cursor/mcp.json",
            "content": {"mcpServers": {"agentos": {"type": "sse", "url": sse_url}}},
        },
        "claude_desktop": {
            "file": "~/AppData/Roaming/Claude/claude_desktop_config.json",
            "content": {"mcpServers": {"agentos": {"type": "sse", "url": sse_url}}},
        },
        "skills_exposed": len(skill_registry.list_skills()),
        "tip": "Copy the relevant config block to your IDE's MCP config file, then reload.",
    }


# ════════════════════════════════════════════════════════════
# CHAT  —  streaming SSE so UI shows words as they arrive
# ════════════════════════════════════════════════════════════

@app.post("/api/v1/run")
async def run_agent(request: RunRequest):
    """Run an agent and return the full result (non-streaming)."""
    try:
        result = await orchestrator.run(
            goal=request.goal,
            user_id=request.user_id,
            user_roles=request.user_roles,
            session_id=request.session_id,
            use_feedback_loop=request.use_feedback_loop,
        )
        return result
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent error: {e}")


@app.post("/api/v1/run/stream")
async def run_agent_stream(request: RunRequest):
    """
    Streaming version — emits real-time Server-Sent Events as the agent
    actually plans, routes, calls tools, and completes.

    Special event: `needs_input`
      When the goal matches a skill but required parameters are missing, the
      stream immediately emits a `needs_input` event with the questions and
      then ends. The UI renders a form; the developer fills it in and posts
      to /api/v1/run/clarify to resume.
    """
    async def event_stream():
        def send(event: str, data: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

        # ── Clarification check — before running the agent ────────────────
        try:
            from src.layer1_orchestration.clarification_engine import clarification_engine
            clarification = clarification_engine.check(
                goal=request.goal,
                session_id=request.session_id,
            )
            if clarification:
                yield send("needs_input", {
                    "session_id": clarification.session_id,
                    "matched_skill": clarification.matched_skill,
                    "skill_description": clarification.skill_description,
                    "original_goal": clarification.original_goal,
                    "confidence": clarification.confidence,
                    "questions": [
                        {
                            "key": q.key,
                            "label": q.label,
                            "description": q.description,
                            "type": q.type,
                            "required": q.required,
                            "options": q.options,
                            "placeholder": q.placeholder,
                            "default": q.default,
                        }
                        for q in clarification.questions
                    ],
                    "message": (
                        f"I found the skill '{clarification.matched_skill}' for your goal. "
                        f"Please fill in the required parameters to continue."
                    ),
                })
                return   # stream ends; UI shows the form
        except Exception:
            pass   # clarification is optional — never blocks execution

        queue: asyncio.Queue = asyncio.Queue()
        result_holder: dict = {}
        error_holder: dict = {}

        async def _run():
            try:
                result_holder["result"] = await orchestrator.run(
                    goal=request.goal,
                    user_id=request.user_id,
                    user_roles=request.user_roles,
                    session_id=request.session_id,
                    event_queue=queue,
                )
            except PermissionError as e:
                error_holder["error"] = str(e)
                error_holder["status"] = 403
            except Exception as e:
                error_holder["error"] = str(e)
            finally:
                await queue.put(None)  # sentinel — signals stream end

        asyncio.create_task(_run())

        # Drain queue until sentinel arrives
        while True:
            item = await queue.get()
            if item is None:
                break
            yield send(item["event"], item["data"])

        if "error" in error_holder:
            yield send("error", {"message": error_holder["error"]})
        else:
            result = result_holder.get("result", {})
            yield send("complete", {
                "result": result.get("result", ""),
                "session_id": result.get("session_id", ""),
                "agent_type": result.get("agent_type", "autonomous"),
                "steps": result.get("steps", 1),
                "trace_id": result.get("trace_id", ""),
            })

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ════════════════════════════════════════════════════════════
# CLARIFICATION  —  resolve missing parameters interactively
# ════════════════════════════════════════════════════════════

class ClarifyRequest(BaseModel):
    session_id: str                          # matches the session_id from needs_input event
    answers: dict[str, Any]                  # {param_name: value} from developer
    user_id: str = "user"
    user_roles: list[str] = ["USER"]


@app.post("/api/v1/run/clarify")
async def clarify_and_run(request: ClarifyRequest):
    """
    Continue a run that was paused for clarification.

    Flow:
      1. Developer got a `needs_input` SSE event with questions
      2. Developer filled in the form
      3. This endpoint resolves the answers into an enriched goal
      4. The agent runs immediately and streams results back

    Returns the same structure as /api/v1/run.
    """
    from src.layer1_orchestration.clarification_engine import clarification_engine

    enriched_goal = clarification_engine.resolve(request.session_id, request.answers)
    if not enriched_goal:
        raise HTTPException(404, f"No pending clarification for session '{request.session_id}'")

    try:
        result = await orchestrator.run(
            goal=enriched_goal,
            user_id=request.user_id,
            user_roles=request.user_roles,
            session_id=request.session_id,
        )
        return {
            **result,
            "clarified": True,
            "answers": request.answers,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Agent error: {e}")


@app.post("/api/v1/run/clarify/stream")
async def clarify_and_run_stream(request: ClarifyRequest):
    """
    Streaming version of /api/v1/run/clarify.
    Resolves answers and streams the agent run as SSE events.
    """
    from src.layer1_orchestration.clarification_engine import clarification_engine

    enriched_goal = clarification_engine.resolve(request.session_id, request.answers)
    if not enriched_goal:
        raise HTTPException(404, f"No pending clarification for session '{request.session_id}'")

    async def event_stream():
        def send(event: str, data: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

        yield send("status", {"message": f"Running with your parameters...", "phase": "clarified"})

        queue: asyncio.Queue = asyncio.Queue()
        result_holder: dict = {}
        error_holder: dict = {}

        async def _run():
            try:
                result_holder["result"] = await orchestrator.run(
                    goal=enriched_goal,
                    user_id=request.user_id,
                    user_roles=request.user_roles,
                    session_id=request.session_id,
                    event_queue=queue,
                )
            except Exception as e:
                error_holder["error"] = str(e)
            finally:
                await queue.put(None)

        asyncio.create_task(_run())

        while True:
            item = await queue.get()
            if item is None:
                break
            yield send(item["event"], item["data"])

        if "error" in error_holder:
            yield send("error", {"message": error_holder["error"]})
        else:
            result = result_holder.get("result", {})
            yield send("complete", {
                "result": result.get("result", ""),
                "session_id": result.get("session_id", ""),
                "agent_type": result.get("agent_type", "autonomous"),
                "steps": result.get("steps", 1),
                "trace_id": result.get("trace_id", ""),
                "clarified": True,
            })

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})



# ════════════════════════════════════════════════════════════
# FEEDBACK  —  Phase 2 (Langfuse) + Phase 8 (analytics)
# ════════════════════════════════════════════════════════════

class FeedbackCreate(BaseModel):
    session_id: str
    trace_id: str = ""                    # Langfuse trace_id — links rating to exact LLM call
    score: int = Field(ge=1, le=5)        # 1–5 stars
    thumbs: str = "none"                  # "up" | "down" | "none"
    tags: list[str] = []                  # ["accurate", "too_slow", "wrong"]
    comment: str = ""
    agent_type: str = ""


@app.post("/api/v1/feedback")
async def submit_feedback(fb: FeedbackCreate):
    """Submit user feedback for an agent response. Links to Langfuse trace."""
    from src.layer5_observability.tracer import tracer

    # Normalise 1-5 stars → 0.0-1.0 for Langfuse score API
    normalised = (fb.score - 1) / 4.0

    # Record in Langfuse (no-op if not configured)
    if fb.trace_id:
        tracer.record_user_feedback(
            trace_id=fb.trace_id,
            score=normalised,
            comment=fb.comment or f"thumbs:{fb.thumbs} tags:{fb.tags}",
        )

    # Persist to Postgres
    record = {
        "id": uuid.uuid4().hex,
        "session_id": fb.session_id,
        "trace_id": fb.trace_id,
        "score": fb.score,
        "normalised_score": normalised,
        "thumbs": fb.thumbs,
        "tags": fb.tags,
        "comment": fb.comment,
        "agent_type": fb.agent_type,
        "created_at": time.time(),
    }
    if db.available:
        try:
            await db._pool.execute(
                """INSERT INTO user_feedback
                   (id, session_id, trace_id, score, normalised_score,
                    thumbs, tags, comment, agent_type, created_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)""",
                record["id"], record["session_id"], record["trace_id"],
                record["score"], record["normalised_score"], record["thumbs"],
                json.dumps(record["tags"]), record["comment"],
                record["agent_type"], record["created_at"],
            )
        except Exception:
            pass   # table may not exist yet — fails silently, Langfuse still recorded

    # Phase 7: Store negative feedback (score ≤ 2) as semantic memory
    if fb.score <= 2:
        try:
            from src.layer6_infrastructure.memory import memory_manager
            await memory_manager.store_negative_feedback(
                session_id=fb.session_id,
                goal="",   # not available from feedback endpoint alone
                result="",
                user_id=fb.session_id,  # use session as user proxy
                score=fb.score,
                comment=fb.comment,
            )
        except Exception:
            pass

    return {"recorded": True, "trace_id": fb.trace_id, "score": fb.score}


@app.get("/api/v1/feedback/analytics")
async def feedback_analytics():
    """Return aggregated feedback stats for the dashboard."""
    if not db.available:
        return {"total": 0, "avg_score": 0, "note": "Postgres offline"}
    try:
        rows = await db._pool.fetch(
            "SELECT score, thumbs, tags, agent_type FROM user_feedback ORDER BY created_at DESC LIMIT 1000"
        )
        if not rows:
            return {"total": 0, "avg_score": 0}
        scores = [r["score"] for r in rows]
        thumbs_up = sum(1 for r in rows if r["thumbs"] == "up")
        by_agent: dict[str, list[int]] = {}
        for r in rows:
            by_agent.setdefault(r["agent_type"] or "unknown", []).append(r["score"])
        return {
            "total": len(rows),
            "avg_score": round(sum(scores) / len(scores), 2),
            "thumbs_up_pct": round(thumbs_up / len(rows) * 100, 1),
            "agent_scores": {k: round(sum(v)/len(v), 2) for k, v in by_agent.items()},
        }
    except Exception as e:
        return {"total": 0, "error": str(e)}


# ════════════════════════════════════════════════════════════
# PHASE 7 — Semantic Memory (mem0ai)
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/memory/{user_id}")
async def get_user_memories(user_id: str):
    """Phase 7: Return all semantic memories stored for a user."""
    from src.layer6_infrastructure.memory import memory_manager
    memories = await memory_manager.get_all_memories(user_id=user_id)
    return {"user_id": user_id, "memories": memories, "count": len(memories)}


@app.delete("/api/v1/memory/{user_id}")
async def clear_user_memories(user_id: str):
    """Phase 7: Clear all memories for a user (GDPR right to erasure)."""
    from src.layer6_infrastructure.memory import memory_manager, _init_client
    client = _init_client()
    if client is None:
        return {"cleared": False, "reason": "mem0ai not configured"}
    try:
        import asyncio
        loop = asyncio.get_event_loop()
        await loop.run_in_executor(None, lambda: client.delete_all(user_id=user_id))
        return {"cleared": True, "user_id": user_id}
    except Exception as e:
        return {"cleared": False, "error": str(e)}


# ════════════════════════════════════════════════════════════
# PHASE 10 — Developer Standards Engine
# ════════════════════════════════════════════════════════════

class StandardCreate(BaseModel):
    name: str
    description: str
    language: str = "any"        # "typescript" | "python" | "csharp" | "any"
    rule: str                    # natural-language rule injected into agent prompts
    severity: str = "required"   # "required" | "preferred" | "informational"


@app.get("/api/v1/standards")
async def list_standards():
    """Phase 10: List all org coding standards."""
    if db.available:
        try:
            rows = await db._pool.fetch("SELECT * FROM coding_standards ORDER BY created_at DESC")
            return {"standards": [dict(r) for r in rows]}
        except Exception:
            pass
    return {"standards": [], "note": "Postgres offline or table not yet created"}


@app.post("/api/v1/standards")
async def create_standard(std: StandardCreate):
    """
    Phase 10: Define an org coding standard.
    All agents will automatically follow this standard via system prompt injection.

    Example:
      POST /api/v1/standards
      { "name": "TypeScript strict", "language": "typescript",
        "rule": "Always use TypeScript strict mode with no implicit any" }
    """
    record = {
        "id": uuid.uuid4().hex,
        "name": std.name,
        "description": std.description,
        "language": std.language,
        "rule": std.rule,
        "severity": std.severity,
        "created_at": time.time(),
    }
    if db.available:
        try:
            await db._pool.execute(
                """INSERT INTO coding_standards (id, name, description, language, rule, severity, created_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                record["id"], record["name"], record["description"],
                record["language"], record["rule"], record["severity"], record["created_at"],
            )
        except Exception as e:
            return {"created": False, "error": str(e)}
    from src.layer4_hooks.standards_hook import invalidate_standards_cache
    invalidate_standards_cache()
    return {"created": True, "standard": record}


@app.delete("/api/v1/standards/{standard_id}")
async def delete_standard(standard_id: str):
    """Phase 10: Delete a coding standard by ID."""
    if db.available:
        try:
            await db._pool.execute("DELETE FROM coding_standards WHERE id=$1", standard_id)
            from src.layer4_hooks.standards_hook import invalidate_standards_cache
            invalidate_standards_cache()
            return {"deleted": True, "id": standard_id}
        except Exception as e:
            return {"deleted": False, "error": str(e)}
    return {"deleted": False, "reason": "Postgres offline"}


# ════════════════════════════════════════════════════════════
# PHASE 5 — Human-in-the-loop approve/reject
# ════════════════════════════════════════════════════════════

@app.post("/api/v1/run/{session_id}/approve")
async def approve_run(session_id: str):
    """
    Phase 5: Approve a paused LangGraph workflow that requires human review.
    Call this after receiving requires_human_review=True in the SSE complete event.
    """
    from src.layer1_orchestration.graph import get_graph
    graph = get_graph()
    if graph is None:
        return {"approved": False, "reason": "LangGraph not enabled (USE_LANGGRAPH=False)"}
    try:
        config = {"configurable": {"thread_id": session_id}}
        await graph.aupdate_state(config, {"human_approved": True})
        return {"approved": True, "session_id": session_id}
    except Exception as e:
        return {"approved": False, "error": str(e)}


@app.post("/api/v1/run/{session_id}/reject")
async def reject_run(session_id: str):
    """Phase 5: Reject and cancel a paused LangGraph workflow."""
    from src.layer1_orchestration.graph import get_graph
    graph = get_graph()
    if graph is None:
        return {"rejected": False, "reason": "LangGraph not enabled"}
    try:
        config = {"configurable": {"thread_id": session_id}}
        await graph.aupdate_state(config, {"human_approved": False, "error": "Rejected by human reviewer"})
        return {"rejected": True, "session_id": session_id}
    except Exception as e:
        return {"rejected": False, "error": str(e)}


# ════════════════════════════════════════════════════════════
# PHASE 6 — A2A Handoff history
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/agents/handoffs")
async def list_handoffs(session_id: str | None = None):
    """Phase 6: View the A2A handoff history (which agent delegated to which)."""
    from src.layer2_agents.handoff import agent_bus
    return {"handoffs": agent_bus.get_history(session_id=session_id)}


@app.post("/api/v1/agents/{agent_id}/handoff")
async def trigger_handoff(agent_id: str, body: dict):
    """
    Phase 6: Trigger an A2A handoff manually.
    Body: { "to_agent": "security_scanner", "task": "scan this code for issues" }
    """
    from src.layer2_agents.handoff import agent_bus
    to_agent = body.get("to_agent", "")
    task = body.get("task", "")
    if not to_agent or not task:
        raise HTTPException(status_code=400, detail="to_agent and task are required")
    result = await agent_bus.delegate(
        from_agent=agent_id,
        to_agent=to_agent,
        task=task,
        payload=body.get("payload", {}),
        session_id=body.get("session_id", ""),
    )
    return {"handoff_id": result.handoff_id, "result": result.result, "success": result.success}


# ════════════════════════════════════════════════════════════
# TASKS
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/tasks")
async def list_tasks():
    # Strip internal keys (e.g. _db_id) before returning to client
    clean = [{k: v for k, v in t.items() if not k.startswith("_")} for t in _tasks]
    return {"tasks": list(reversed(clean))}


@app.post("/api/v1/tasks")
async def create_task(task: TaskCreate, background: BackgroundTasks):
    global _task_id
    _task_id += 1
    t = {
        "id": _task_id,
        "goal": task.goal,
        "agent_type": task.agent_type,
        "schedule": task.schedule,
        "user_id": task.user_id,
        "status": "running",
        "result": None,
        "created_at": time.strftime("%H:%M:%S"),
        "session_id": None,
    }
    _tasks.append(t)

    async def run_bg():
        try:
            result = await orchestrator.run(
                goal=task.goal, user_id=task.user_id, user_roles=["USER", "LEAD"]
            )
            t["status"] = "done"
            t["result"] = result.get("result", "")
            t["session_id"] = result.get("session_id")
            t["agent_type"] = result.get("agent_type", task.agent_type)
            # Persist update to Postgres
            if db.available and t.get("_db_id"):
                await db.update_task(
                    t["_db_id"],
                    status="done",
                    result=str(t["result"]),
                    session_id=t["session_id"],
                    agent_type=t["agent_type"],
                )
        except Exception as e:
            t["status"] = "failed"
            t["result"] = str(e)
            if db.available and t.get("_db_id"):
                await db.update_task(t["_db_id"], status="failed", result=str(e))

    # Persist to Postgres (fire-and-forget; store DB id back on the dict)
    async def _persist_and_run():
        db_id = await db.insert_task(t)
        if db_id:
            t["_db_id"] = db_id
        await run_bg()

    background.add_task(_persist_and_run)
    return {k: v for k, v in t.items() if not k.startswith("_")}


@app.get("/api/v1/tasks/{task_id}")
async def get_task(task_id: int):
    # 1. Check in-memory store first
    t = next((x for x in _tasks if x["id"] == task_id), None)
    if t:
        return {k: v for k, v in t.items() if not k.startswith("_")}
    # 2. Fall back to Postgres (task may have been loaded at a previous startup)
    t = await db.get_task(task_id)
    if t:
        return t
    raise HTTPException(404, "Task not found")


@app.delete("/api/v1/tasks/{task_id}")
async def delete_task(task_id: int):
    global _tasks
    _tasks = [t for t in _tasks if t["id"] != task_id]
    # Also remove from Postgres so it doesn't re-appear after restart
    await db.delete_task(task_id)
    return {"deleted": task_id}


# ════════════════════════════════════════════════════════════
# AGENTS
# ════════════════════════════════════════════════════════════

# ════════════════════════════════════════════════════════════
# AGENTS — full CRUD + run + history
# ════════════════════════════════════════════════════════════

class AgentCreateRequest(BaseModel):
    name: str
    archetype: str = "autonomous"
    icon: str = "🤖"
    description: str = ""
    system_prompt: str = "You are a helpful AI agent."
    allowed_skills: list[str] = []
    max_iterations: int = 10
    max_cost_usd: float = 0.50
    tags: list[str] = []
    pipeline_steps: list[dict] = []
    event_triggers: list[str] = []
    created_by: str = "ui-user"

class AgentUpdateRequest(BaseModel):
    name: str | None = None
    icon: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    allowed_skills: list[str] | None = None
    max_iterations: int | None = None
    max_cost_usd: float | None = None
    tags: list[str] | None = None
    is_active: bool | None = None
    pipeline_steps: list[dict] | None = None
    event_triggers: list[str] | None = None

class AgentRunRequest(BaseModel):
    goal: str
    user_id: str = "ui-user"
    user_roles: list[str] = ["USER", "LEAD"]
    session_id: str | None = None
    use_feedback_loop: bool = False


@app.get("/api/v1/agents")
async def list_agents():
    """List all active agents from the registry (live from Postgres)."""
    agents = agent_registry.list(include_inactive=False)
    return {"agents": [a.to_api_dict() for a in agents]}


@app.get("/api/v1/agents/{agent_id}")
async def get_agent(agent_id: str):
    defn = agent_registry.get(agent_id)
    if not defn:
        raise HTTPException(404, f"Agent '{agent_id}' not found")
    return defn.to_api_dict()


@app.post("/api/v1/agents")
async def create_agent(req: AgentCreateRequest):
    defn = await agent_registry.create(req.model_dump())
    return defn.to_api_dict()


@app.put("/api/v1/agents/{agent_id}")
async def update_agent(agent_id: str, req: AgentUpdateRequest):
    try:
        data = {k: v for k, v in req.model_dump().items() if v is not None}
        defn = await agent_registry.update(agent_id, data)
        return defn.to_api_dict()
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete("/api/v1/agents/{agent_id}")
async def delete_agent(agent_id: str):
    try:
        await agent_registry.delete(agent_id)
        return {"deleted": agent_id, "note": "soft-deleted (is_active=False)"}
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.post("/api/v1/agents/{agent_id}/run")
async def run_specific_agent(agent_id: str, request: AgentRunRequest, background: BackgroundTasks):
    """Run a specific configured agent by its ID."""
    defn = agent_registry.get(agent_id)
    if not defn:
        raise HTTPException(404, f"Agent '{agent_id}' not found")
    if not defn.is_active:
        raise HTTPException(400, f"Agent '{agent_id}' is inactive")

    global _task_id
    _task_id += 1
    t = {
        "id": _task_id,
        "goal": request.goal,
        "agent_type": agent_id,
        "schedule": "now",
        "status": "running",
        "result": None,
        "session_id": request.session_id,
        "user_id": request.user_id,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    _tasks.append(t)

    async def run_bg():
        try:
            result = await orchestrator.run(
                goal=request.goal,
                user_id=request.user_id,
                user_roles=request.user_roles,
                session_id=request.session_id,
                use_feedback_loop=request.use_feedback_loop,
                agent_id=agent_id,
            )
            t["status"] = "completed"
            t["result"] = str(result.get("result", ""))
            t["session_id"] = result.get("session_id", t["session_id"])
            if db.available and t.get("_db_id"):
                await db.update_task(t["_db_id"], status="completed",
                                     result=t["result"], session_id=t["session_id"])
        except Exception as e:
            t["status"] = "failed"
            t["result"] = str(e)
            if db.available and t.get("_db_id"):
                await db.update_task(t["_db_id"], status="failed", result=str(e))

    async def _persist_and_run():
        db_id = await db.insert_task(t)
        if db_id:
            t["_db_id"] = db_id
        await run_bg()

    background.add_task(_persist_and_run)
    return {k: v for k, v in t.items() if not k.startswith("_")}


@app.get("/api/v1/agents/{agent_id}/runs")
async def agent_run_history(agent_id: str, limit: int = 20):
    """Return the last N runs for a specific agent (from agent_runs table)."""
    runs = await db.list_agent_runs(agent_id, limit=limit)
    return {"agent_id": agent_id, "runs": runs, "count": len(runs)}


@app.get("/api/v1/skill-groups")
async def list_skill_groups():
    """
    Return all skill groups — Python-declared (always fresh) merged with
    user-defined groups from Postgres.  Each group carries its member skill
    dicts so the UI can render everything in one request.
    """
    from src.layer3_skills.registry import skill_group_registry
    all_skills = skill_registry.list_skills_full(include_internal=False)

    # Python-declared groups (rebuilt on every import)
    groups = skill_group_registry.as_grouped(all_skills)

    # Merge user-defined groups from Postgres (won't exist until user creates one)
    if db.available:
        user_groups = await db.list_skill_groups()
        skill_map   = {s["name"]: s for s in all_skills}
        for ug in user_groups:
            member_skills = [skill_map[m] for m in ug.get("members", []) if m in skill_map]
            ug["skills"]      = member_skills
            ug["skill_count"] = len(member_skills)
            # Replace if already present (user override), else append
            existing_idx = next((i for i, g in enumerate(groups) if g["id"] == ug["id"]), None)
            if existing_idx is not None:
                groups[existing_idx] = ug
            else:
                groups.append(ug)

    return {"groups": groups, "count": len(groups)}


class SkillGroupCreateRequest(BaseModel):
    id: str
    label: str
    icon: str = "⚙️"
    description: str = ""
    category: str = "custom"
    connector_type: str = ""
    members: list[str] = []
    tags: list[str] = []


@app.post("/api/v1/skill-groups")
async def create_skill_group(req: SkillGroupCreateRequest):
    """Create a user-defined skill group and persist to Postgres."""
    from src.layer3_skills.registry import skill_group_registry, SkillGroup
    data = req.model_dump()
    data["source"] = "user-defined"
    if db.available:
        await db.upsert_skill_group(data)
    # Also register in memory for the current server session
    skill_group_registry.register(SkillGroup(
        id=data["id"], label=data["label"], icon=data["icon"],
        description=data["description"], category=data["category"],
        connector_type=data["connector_type"], members=data["members"],
        tags=data["tags"], source="user-defined",
    ))
    return data


@app.put("/api/v1/skill-groups/{group_id}")
async def update_skill_group(group_id: str, req: SkillGroupCreateRequest):
    """Update a user-defined group (rename, change members, etc.)."""
    from src.layer3_skills.registry import skill_group_registry, SkillGroup
    data = req.model_dump()
    data["id"] = group_id
    data["source"] = "user-defined"
    if db.available:
        await db.upsert_skill_group(data)
    skill_group_registry.register(SkillGroup(
        id=group_id, label=data["label"], icon=data["icon"],
        description=data["description"], category=data["category"],
        connector_type=data["connector_type"], members=data["members"],
        tags=data["tags"], source="user-defined",
    ))
    return data


@app.delete("/api/v1/skill-groups/{group_id}")
async def delete_skill_group(group_id: str):
    """Delete a user-defined group (does NOT delete the member skills)."""
    from src.layer3_skills.registry import skill_group_registry
    if db.available:
        await db.delete_skill_group(group_id)
    # Remove from in-memory registry
    skill_group_registry._groups.pop(group_id, None)
    return {"deleted": group_id}


# ════════════════════════════════════════════════════════════
# SKILLS
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/skills")
async def list_skills():
    tools = skill_registry.as_tools()
    return {
        "count": len(tools),
        "skills": [
            {
                "name": t["name"],
                "description": t["description"],
                "type": "connector" if any(x in t["name"] for x in ["github","jira","slack"]) else "builtin",
                "enabled": True,
                "params": list(t.get("input_schema", {}).get("properties", {}).keys()),
            }
            for t in tools
        ],
    }


# ════════════════════════════════════════════════════════════
# WEBHOOK
# ════════════════════════════════════════════════════════════

@app.post("/api/v1/webhook")
async def webhook_listener(payload: WebhookPayload, background: BackgroundTasks):
    event_to_goal = {
        "pr_opened":   f"Review the pull request: {payload.payload}",
        "alert_fired": f"Investigate and triage this alert: {payload.payload}",
        "deploy_done": f"Run smoke tests for deployment: {payload.payload}",
    }
    goal = event_to_goal.get(payload.event_type, f"Handle event '{payload.event_type}': {payload.payload}")
    return await create_task(TaskCreate(goal=goal, user_id=f"webhook:{payload.source}"), background)


# ════════════════════════════════════════════════════════════
# METRICS
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/metrics")
async def get_metrics():
    summary = metrics_collector.summary()
    summary["active_tasks"] = sum(1 for t in _tasks if t["status"] == "running")
    summary["total_tasks"] = len(_tasks)
    return summary


# ════════════════════════════════════════════════════════════
# SKILL STORE — browse, install, uninstall, test, analytics
# ════════════════════════════════════════════════════════════

class InstallPreviewRequest(BaseModel):
    skills: list[dict]                    # SkillRecord dicts from builder
    connector: dict | None = None         # optional new connector to create first

class SkillFormRequest(BaseModel):
    name: str
    description: str = ""
    category: str = "custom"
    icon: str = "⚙️"
    tags: list[str] = []
    parameters: list[dict] = []
    implementation_type: str = "echo"    # http | prompt | echo
    connector_id: str = ""
    system_prompt: str = ""
    user_template: str = "{input}"
    max_tokens: int = 2048
    method: str = "POST"
    path: str = ""
    body_template: dict = {}
    params_template: dict = {}

class DescriptionRequest(BaseModel):
    description: str

class OpenAPIRequest(BaseModel):
    spec: str | dict                      # raw YAML/JSON string or already-parsed dict
    connector_id: str = ""

class DocImportRequest(BaseModel):
    content: str
    filename: str = "document.md"

class ConnectorCreateRequest(BaseModel):
    name: str
    type: str = "rest"
    base_url: str = ""
    auth_type: str = "none"
    credentials: dict = {}
    headers: dict = {}
    timeout_s: int = 30


@app.get("/api/v1/store/skills")
async def store_browse(
    category: str | None = None,
    source_type: str | None = None,
    search: str | None = None,
):
    """Browse the full skill catalog (Python + dynamic)."""
    skills = skill_store.browse(category=category, source_type=source_type, search=search)
    return {
        "count": len(skills),
        "skills": skills,
        "categories": skill_store.categories(),
        "source_icons": skill_store.source_icons(),
    }


@app.get("/api/v1/store/skills/{name}")
async def store_get_skill(name: str):
    skill = skill_store.get(name)
    if not skill:
        raise HTTPException(404, f"Skill '{name}' not found")
    return skill


@app.post("/api/v1/store/skills/{name}/uninstall")
async def store_uninstall(name: str):
    try:
        await skill_store.uninstall(name)
        return {"uninstalled": name}
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/v1/store/skills/{name}/test")
async def store_test_skill(name: str, body: dict = {}):
    """Execute a skill directly with provided arguments (test sandbox)."""
    from src.layer3_skills.registry import skill_registry
    sk = skill_registry.get(name)
    if not sk:
        raise HTTPException(404, f"Skill '{name}' not found in registry")

    # The UI sends {"args": {...}} — unwrap to get the flat kwargs the skill expects.
    # Also accept a flat body (e.g. direct API calls or legacy format).
    if "args" in body and isinstance(body["args"], dict):
        arguments = body["args"]
    else:
        arguments = body

    start = time.time()
    try:
        result = await skill_registry.invoke(name, arguments)
        return {
            "skill": name, "success": True,
            "result": str(result)[:2000],
            "latency_ms": round((time.time() - start) * 1000, 1),
        }
    except Exception as e:
        return {
            "skill": name, "success": False,
            "error": str(e),
            "latency_ms": round((time.time() - start) * 1000, 1),
        }


@app.post("/api/v1/store/build/install-preview")
async def store_install_preview(req: InstallPreviewRequest):
    """
    Finalize and install skills that were previewed by the builder.
    Optionally creates a connector first.
    """
    connector_id = ""
    if req.connector:
        cfg = await connector_manager.add(
            name=req.connector.get("name", "connector"),
            type_=req.connector.get("type", "rest"),
            base_url=req.connector.get("base_url", ""),
            auth_type=req.connector.get("auth_type", "none"),
            credentials=req.connector.get("credentials", {}),
            headers=req.connector.get("headers", {}),
            timeout_s=req.connector.get("timeout_s", 30),
        )
        connector_id = cfg.id

    from src.layer3_skills.skill_store import SkillRecord
    records = []
    for d in req.skills:
        r = SkillRecord(
            name=d["name"],
            description=d.get("description", ""),
            category=d.get("category", "custom"),
            source_type=d.get("source_type", "ui-built"),
            icon=d.get("icon", "⚙️"),
            version=d.get("version", "1.0.0"),
            connector_id=connector_id or d.get("connector_id") or None,
            tags=d.get("tags", []),
            parameters=d.get("parameters", []),
            implementation=d.get("implementation", {"type": "echo"}),
        )
        records.append(r)

    installed = await skill_store.install_many(records)
    return {"installed": len(installed), "skills": installed}


@app.post("/api/v1/store/build/from-form")
async def store_build_form(req: SkillFormRequest):
    """Create a skill from the UI form builder."""
    record = await skill_builder.from_form(req.model_dump())
    return {"preview": [record.to_dict()]}


@app.post("/api/v1/store/build/from-description")
async def store_build_description(req: DescriptionRequest):
    """Generate skill definition(s) from a plain-English description using the LLM."""
    records = await skill_builder.from_description(req.description)
    return {"preview": [r.to_dict() for r in records]}


@app.post("/api/v1/store/build/from-openapi")
async def store_build_openapi(req: OpenAPIRequest):
    """Parse an OpenAPI spec and generate one skill per endpoint (deterministic, no LLM)."""
    records = await skill_builder.from_openapi(req.spec, connector_id=req.connector_id)
    return {"preview": [r.to_dict() for r in records], "count": len(records)}


@app.post("/api/v1/store/build/from-document")
async def store_build_document(req: DocImportRequest):
    """Extract skills from a document using the configured LLM (Anthropic/OpenAI/Ollama)."""
    records = await skill_builder.from_document(req.content, req.filename)
    return {"preview": [r.to_dict() for r in records], "count": len(records)}


class PythonSkillRequest(BaseModel):
    code: str       # Full Python source — must contain at least one @skill decorator
    filename: str = ""   # Optional override; defaults to first skill name found

@app.post("/api/v1/store/build/from-python")
async def store_build_python(req: PythonSkillRequest):
    """
    Install a Python skill written in the UI.

    Steps:
      1. Validate Python syntax (py_compile)
      2. Write to src/layer3_skills/user_skills/<name>.py
      3. importlib-import the module so @skill decorators self-register
      4. Return the list of newly registered skill names
    """
    import py_compile, importlib, importlib.util, tempfile, pathlib, re

    code = req.code.strip()
    if not code:
        raise HTTPException(400, "Code is empty.")

    # ── 1. Syntax check ─────────────────────────────────────────────────────
    with tempfile.NamedTemporaryFile(suffix=".py", mode="w",
                                     encoding="utf-8", delete=False) as tmp:
        tmp.write(code)
        tmp_path = tmp.name
    try:
        py_compile.compile(tmp_path, doraise=True)
    except py_compile.PyCompileError as e:
        import os; os.unlink(tmp_path)
        raise HTTPException(400, f"Syntax error: {e}")
    import os; os.unlink(tmp_path)

    # ── 2. Derive filename from first @skill name= in the code ───────────────
    names_in_code = re.findall(r'@skill\s*\(\s*name\s*=\s*["\']([^"\']+)["\']', code)
    if not names_in_code:
        raise HTTPException(400, 'No @skill(name=...) decorator found. '
                                 'Wrap your function with @skill.')

    file_stem = req.filename.removesuffix(".py") if req.filename else names_in_code[0]
    # Sanitise to safe filename
    file_stem = re.sub(r'[^a-zA-Z0-9_]', '_', file_stem)

    user_skills_dir = pathlib.Path(__file__).parent.parent.parent / "src" / "layer3_skills" / "user_skills"
    user_skills_dir.mkdir(parents=True, exist_ok=True)
    # Ensure package init exists
    init = user_skills_dir / "__init__.py"
    if not init.exists():
        init.write_text("")

    skill_path = user_skills_dir / f"{file_stem}.py"

    # ── 3. Prepend required import if missing ────────────────────────────────
    if "from src.layer3_skills.registry import skill" not in code and \
       "from src.layer3_skills.registry import" not in code:
        code = (
            "import os, sys\n"
            "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../..'))\n"
            "from src.layer3_skills.registry import skill\n\n"
        ) + code

    skill_path.write_text(code, encoding="utf-8")

    # ── 4. Snapshot registered skills before import ──────────────────────────
    before = set(skill_registry.list_skills())

    # ── 5. Dynamically import / reload the module ────────────────────────────
    module_name = f"src.layer3_skills.user_skills.{file_stem}"
    try:
        if module_name in sys.modules:
            importlib.reload(sys.modules[module_name])
        else:
            spec = importlib.util.spec_from_file_location(module_name, skill_path)
            mod  = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = mod
            spec.loader.exec_module(mod)
    except Exception as e:
        skill_path.unlink(missing_ok=True)
        raise HTTPException(500, f"Import error: {e}")

    # ── 6. Collect newly registered skills ───────────────────────────────────
    after    = set(skill_registry.list_skills())
    new_names = list(after - before)
    if not new_names:
        # Skills may have been re-registered (same name already existed)
        new_names = [n for n in names_in_code if n in after]

    return {
        "installed": len(new_names),
        "skills": new_names,
        "file": str(skill_path),
        "message": f"Registered {len(new_names)} skill(s): {', '.join(new_names)}",
    }


# ════════════════════════════════════════════════════════════
# AI PORTAL — PROJECTS & DOCUMENT INTELLIGENCE
# ════════════════════════════════════════════════════════════

import time as _time
import uuid as _uuid
from fastapi import UploadFile, File, Form

class ProjectApproveRequest(BaseModel):
    approved_by: str = "ui-user"
    comment: str = ""

class ProjectRejectRequest(BaseModel):
    rejected_by: str = "ui-user"
    comment: str = ""

class IntentUpdateRequest(BaseModel):
    project_name: str | None = None
    bounded_contexts: list[str] | None = None
    integrations: list[dict] | None = None
    user_roles: list[str] | None = None
    nfrs: list[dict] | None = None
    compliance_scope: list[str] | None = None
    tech_stack_hints: list[str] | None = None


@app.get("/api/v1/patterns")
async def list_patterns():
    """Return available architectural patterns for project creation."""
    return {"patterns": ARCHITECTURAL_PATTERNS}


@app.post("/api/v1/projects/analyze")
async def analyze_project_documents(
    files: list[UploadFile] = File(...),
    project_name: str = Form(""),
    pattern: str = Form("angular-mfe-dotnet-cqrs"),
    team: str = Form(""),
    compliance_scope: str = Form("[]"),
):
    """
    Phase 1 entry point — upload BRD/HLD/ICD documents, extract structured
    intent via LLM, create the project record, and initialize the workflow.

    Supports: PDF, Word (.docx), Markdown, plain text.
    """
    import json as _json

    # 1. Extract text from all uploaded files
    text_chunks: dict[str, str] = {}
    for f in files:
        raw = await f.read()
        text = document_intelligence.extract_text(raw, f.filename or "document.txt")
        text_chunks[f.filename or "document.txt"] = text

    if not text_chunks:
        raise HTTPException(400, "No files uploaded.")

    # 2. Extract structured intent via LLM
    intent = await document_intelligence.extract_intent(
        text_chunks=text_chunks,
        project_name=project_name,
    )

    # 3. Create project record in DB
    project_id = _uuid.uuid4().hex
    now = _time.time()
    try:
        compliance_list = _json.loads(compliance_scope) if compliance_scope else []
    except Exception:
        compliance_list = []

    if db.available:
        try:
            await db._pool.execute(
                """INSERT INTO projects
                   (id, name, description, pattern, team, compliance_scope, tech_stack,
                    current_stage, status, created_by, created_at, updated_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$11)""",
                project_id,
                intent.project_name or project_name or "New Project",
                intent.raw_summary,
                pattern,
                team,
                _json.dumps(intent.compliance_scope or compliance_list),
                _json.dumps(intent.tech_stack_hints),
                "intent_extraction",
                "active",
                "ui-user",
                now,
            )
        except Exception as e:
            raise HTTPException(500, f"DB error: {e}")

    # 4. Initialize workflow state machine
    await workflow_engine.initialize_project(project_id, created_by="ui-user")

    # 5. Save the structured intent as a versioned artifact
    intent_dict = intent.to_dict()
    artifact_id = await artifact_store.save(
        project_id=project_id,
        stage="intent_extraction",
        artifact_type="structured_intent",
        content=intent_dict,
        content_text="\n\n".join(text_chunks.values())[:5000],
        filename=", ".join(text_chunks.keys()),
        created_by="ui-user",
    )

    # 6. Save raw text as a separate artifact
    for fname, text in text_chunks.items():
        await artifact_store.save(
            project_id=project_id,
            stage="intent_extraction",
            artifact_type="raw_text",
            content={"filename": fname},
            content_text=text[:10000],
            filename=fname,
            created_by="ui-user",
        )

    return {
        "project_id": project_id,
        "intent": intent_dict,
        "artifact_id": artifact_id,
        "files_processed": list(text_chunks.keys()),
        "confidence": intent.confidence,
        "stage": "intent_extraction",
        "status": "awaiting_review",
    }


@app.get("/api/v1/projects")
async def list_projects():
    """List all projects with their current stage and status."""
    if not db.available:
        return {"projects": []}
    try:
        rows = await db._pool.fetch(
            """SELECT id, name, description, pattern, team, compliance_scope,
                      current_stage, status, created_by, created_at, updated_at
               FROM projects ORDER BY updated_at DESC"""
        )
        return {"projects": [dict(r) for r in rows]}
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/v1/projects/{project_id}")
async def get_project(project_id: str):
    """Get project detail including current workflow state."""
    if not db.available:
        raise HTTPException(503, "Database unavailable")
    try:
        row = await db._pool.fetchrow("SELECT * FROM projects WHERE id=$1", project_id)
        if not row:
            raise HTTPException(404, "Project not found")
        state = await workflow_engine.get_state(project_id)
        stages = await workflow_engine.get_all_stages(project_id)
        return {
            "project": dict(row),
            "workflow": state.to_dict() if state else None,
            "stages": stages,
            "pipeline_stages": PIPELINE_STAGES,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/v1/projects/{project_id}/intent")
async def get_project_intent(project_id: str):
    """Return the latest structured intent artifact for a project."""
    artifact = await artifact_store.get(project_id, "intent_extraction", "latest")
    if not artifact:
        raise HTTPException(404, "Intent not found — run document analysis first.")
    return {"intent": artifact.content, "artifact_id": artifact.id, "version": artifact.version}


@app.put("/api/v1/projects/{project_id}/intent")
async def update_project_intent(project_id: str, req: IntentUpdateRequest):
    """User edits the extracted intent fields before approving."""
    existing = await artifact_store.get(project_id, "intent_extraction", "latest")
    if not existing:
        raise HTTPException(404, "No intent artifact found")

    # Merge changes
    updated = dict(existing.content)
    for field_name, value in req.model_dump(exclude_none=True).items():
        updated[field_name] = value

    # Save as a new version
    artifact_id = await artifact_store.save(
        project_id=project_id,
        stage="intent_extraction",
        artifact_type="structured_intent",
        content=updated,
        content_text=existing.content_text,
        filename=existing.filename,
        created_by="ui-user",
    )
    return {"artifact_id": artifact_id, "intent": updated}


@app.post("/api/v1/projects/{project_id}/approve")
async def approve_project_stage(project_id: str, req: ProjectApproveRequest):
    """Approve the current stage and advance the workflow."""
    state = await workflow_engine.approve(
        project_id, approved_by=req.approved_by, comment=req.comment
    )
    # Update project updated_at
    if db.available:
        try:
            await db._pool.execute(
                "UPDATE projects SET updated_at=$1 WHERE id=$2", _time.time(), project_id
            )
        except Exception:
            pass
    return {"workflow": state.to_dict(), "message": f"Approved — now in '{state.current_stage}'"}


@app.post("/api/v1/projects/{project_id}/reject")
async def reject_project_stage(project_id: str, req: ProjectRejectRequest):
    """Reject the current stage with comments."""
    state = await workflow_engine.reject(
        project_id, rejected_by=req.rejected_by, comment=req.comment
    )
    return {"workflow": state.to_dict(), "message": f"Rejected — reverted to '{state.current_stage}'"}


@app.get("/api/v1/projects/{project_id}/stages")
async def get_project_stages(project_id: str):
    """Return all stage records for the project timeline."""
    stages = await workflow_engine.get_all_stages(project_id)
    return {"stages": stages, "pipeline_stages": PIPELINE_STAGES}


@app.get("/api/v1/projects/{project_id}/artifacts")
async def get_project_artifacts(project_id: str):
    """List all artifacts for a project."""
    artifacts = await artifact_store.list_for_project(project_id)
    return {"artifacts": artifacts}


@app.get("/api/v1/projects/{project_id}/artifacts/{artifact_id}")
async def get_artifact(project_id: str, artifact_id: str):
    """Get a single artifact's full content."""
    if not db.available:
        raise HTTPException(503, "Database unavailable")
    try:
        import json as _json
        row = await db._pool.fetchrow(
            "SELECT * FROM project_artifacts WHERE id=$1 AND project_id=$2",
            artifact_id, project_id,
        )
        if not row:
            raise HTTPException(404, "Artifact not found")
        d = dict(row)
        d["content"] = _json.loads(d["content"]) if isinstance(d["content"], str) else (d["content"] or {})
        return {"artifact": d}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, str(e))


@app.get("/api/v1/projects/{project_id}/tasks")
async def get_project_execution_tasks(project_id: str):
    """Return status of parallel execution tasks for this project."""
    return {"tasks": workflow_engine.get_task_status(project_id)}


# ── Portfolio health ──────────────────────────────────────────────────────────

@app.get("/api/v1/portfolio/health")
async def portfolio_health():
    """Cross-project health: framework status, CVEs, PR scores, stage distribution."""
    if not db.available:
        return {"projects": [], "summary": {}}
    try:
        import json as _json
        projects = await db._pool.fetch(
            "SELECT id, name, pattern, current_stage, status FROM projects ORDER BY updated_at DESC"
        )
        cve_counts = await db._pool.fetch(
            "SELECT project_id, COUNT(*) AS cnt, severity FROM cve_findings GROUP BY project_id, severity"
        )
        pr_scores = await db._pool.fetch(
            "SELECT project_id, AVG(score_total) AS avg_score FROM pr_reviews GROUP BY project_id"
        )

        cve_map: dict = {}
        for r in cve_counts:
            cve_map.setdefault(r["project_id"], {})[r["severity"]] = r["cnt"]

        score_map = {r["project_id"]: round(float(r["avg_score"] or 0), 2) for r in pr_scores}

        health = []
        for p in projects:
            pid = p["id"]
            health.append({
                "project_id": pid,
                "name": p["name"],
                "pattern": p["pattern"],
                "current_stage": p["current_stage"],
                "status": p["status"],
                "cve_summary": cve_map.get(pid, {}),
                "avg_pr_score": score_map.get(pid),
            })

        return {
            "projects": health,
            "summary": {
                "total": len(health),
                "active": sum(1 for h in health if h["status"] == "active"),
                "with_cves": sum(1 for h in health if h["cve_summary"]),
            },
        }
    except Exception as e:
        raise HTTPException(500, str(e))


# ════════════════════════════════════════════════════════════
# CONNECTORS — CRUD + test
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/connectors/templates")
async def connector_templates():
    """
    Return pre-built connector templates so the UI can offer one-click setup
    for GitHub, Jira, Slack, GitLab, and custom REST APIs.
    Also callable from MCP via the list_connector_templates tool.
    """
    from src.layer0_interface.mcp_server import _get_connector_templates
    return {"templates": _get_connector_templates()}


@app.get("/api/v1/connectors")
async def list_connectors():
    connectors = connector_manager.list()
    # Enrich: count linked skills per connector
    all_sds = skill_registry.list_skills_full(include_internal=False)
    skill_by_connector: dict = {}
    for sk in all_sds:
        cid = sk.get("connector_id")
        if cid:
            skill_by_connector.setdefault(cid, []).append(sk["name"])
    for c in connectors:
        c["linked_skills"] = skill_by_connector.get(c["id"], [])
    return {"connectors": connectors}


@app.post("/api/v1/connectors")
async def create_connector(req: ConnectorCreateRequest):
    cfg = await connector_manager.add(
        name=req.name, type_=req.type, base_url=req.base_url,
        auth_type=req.auth_type, credentials=req.credentials,
        headers=req.headers, timeout_s=req.timeout_s,
    )
    return cfg.to_dict(redact=True)


class ConnectorUpdateRequest(BaseModel):
    name: str | None = None
    base_url: str | None = None
    auth_type: str | None = None
    credentials: dict | None = None
    headers: dict | None = None
    timeout_s: int | None = None


@app.put("/api/v1/connectors/{connector_id}")
async def update_connector(connector_id: str, req: ConnectorUpdateRequest):
    """Update an existing connector (e.g. rotate credentials without deleting)."""
    try:
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        cfg = await connector_manager.update(connector_id, **updates)
        return cfg.to_dict(redact=True)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/api/v1/connectors/{connector_id}/test")
async def test_connector(connector_id: str):
    """
    Test connector connectivity. For GitHub returns authenticated username.
    For Jira returns account name. For others returns HTTP status.
    """
    try:
        result = await connector_manager.test(connector_id)
        return result
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.delete("/api/v1/connectors/{connector_id}")
async def delete_connector(connector_id: str):
    await connector_manager.delete(connector_id)
    return {"deleted": connector_id}


# ════════════════════════════════════════════════════════════
# SKILL ANALYTICS — Redis counters
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/store/analytics")
async def skill_analytics():
    """Return call counts for all skills (from Redis)."""
    if not cache.available:
        return {"analytics": {}}
    try:
        pattern = "skill:calls:*"
        keys = await cache._redis.keys(pattern)
        analytics = {}
        for key in keys:
            skill_name = key.replace("skill:calls:", "")
            count = await cache._redis.get(key)
            analytics[skill_name] = int(count or 0)
        return {"analytics": analytics}
    except Exception:
        return {"analytics": {}}


# ════════════════════════════════════════════════════════════
# SKILL PACK DISTRIBUTION  —  IDE-native skill installation
# ════════════════════════════════════════════════════════════

from src.layer3_skills.skill_pack import skill_pack_registry, ide_installer
from fastapi.responses import Response as _Response

@app.get("/api/v1/store/skill-packs")
async def list_skill_packs(category: str | None = None, tag: str | None = None):
    """
    List all available skill packs.
    A skill pack is a curated bundle of skills installable into any IDE as
    native instruction files (VS Code, Cursor, Windsurf, Codex, Claude).
    """
    packs = skill_pack_registry.list_packs()
    if category:
        packs = [p for p in packs if p.get("category") == category]
    if tag:
        packs = [p for p in packs if tag.lower() in [t.lower() for t in p.get("tags", [])]]
    return {"packs": packs, "total": len(packs)}


@app.get("/api/v1/store/skill-packs/{pack_id}")
async def get_skill_pack(pack_id: str):
    """Get details and file manifest for a specific skill pack."""
    pack = skill_pack_registry.get(pack_id)
    if not pack:
        raise HTTPException(404, f"Skill pack '{pack_id}' not found")

    skills = pack.resolve_skills()
    files = ide_installer.build_file_tree(pack)

    return {
        "id":          pack.id,
        "label":       pack.label,
        "description": pack.description,
        "icon":        pack.icon,
        "category":    pack.category,
        "tags":        pack.tags,
        "version":     pack.version,
        "author":      pack.author,
        "skills": [
            {
                "name":        sk.name,
                "description": sk.description,
                "category":    getattr(sk, "category", "custom"),
                "tags":        getattr(sk, "tags", []) or [],
                "parameters": [
                    {"name": k, "description": v.get("description", k),
                     "required": k in sk.schema.get("input_schema", {}).get("required", [])}
                    for k, v in sk.schema.get("input_schema", {}).get("properties", {}).items()
                ],
            }
            for sk in skills
        ],
        "files_created": list(files.keys()),
        "file_count": len(files),
        "ide_targets": ["vscode", "cursor", "windsurf", "codex", "claude"],
        "install_methods": {
            "zip_download": f"/api/v1/store/skill-packs/{pack_id}/download",
            "json_manifest": f"/api/v1/store/skill-packs/{pack_id}/manifest",
            "mcp_tool": "install_skill_pack",
        },
    }


@app.get("/api/v1/store/skill-packs/{pack_id}/manifest")
async def skill_pack_manifest(pack_id: str, ide: str | None = None):
    """
    Return the full JSON file manifest for a skill pack.
    The IDE's AI assistant uses this to create the files locally.

    ?ide=vscode|cursor|windsurf|codex|claude  — filter to one IDE
    """
    pack = skill_pack_registry.get(pack_id)
    if not pack:
        raise HTTPException(404, f"Skill pack '{pack_id}' not found")

    ide_targets = [ide] if ide else None
    files = ide_installer.build_file_tree(pack, ide_targets)

    return {
        "pack_id":      pack.id,
        "pack_label":   pack.label,
        "version":      pack.version,
        "file_count":   len(files),
        "files": [
            {"path": path, "content": content}
            for path, content in files.items()
        ],
        "instructions": (
            "Create each file at the given relative path in your project root. "
            "For ZIP install: GET /download. "
            "For MCP install: call MCP tool install_skill_pack."
        ),
    }


@app.get("/api/v1/store/skill-packs/{pack_id}/download")
async def download_skill_pack(pack_id: str, ide: str | None = None):
    """
    Download a skill pack as a ZIP archive.
    Extract to your project root to install all IDE files.

    ?ide=vscode|cursor|windsurf|codex|claude  — filter to one IDE (default: all)

    Usage:
      curl -o skill-pack.zip https://agentos.company.com/api/v1/store/skill-packs/dotnet-cqrs/download
      unzip skill-pack.zip -d ./my-project/
    """
    pack = skill_pack_registry.get(pack_id)
    if not pack:
        raise HTTPException(404, f"Skill pack '{pack_id}' not found")

    ide_targets = [ide] if ide else None
    zip_bytes = ide_installer.build_zip(pack, ide_targets)

    filename = f"agentos-{pack_id}-skills.zip"
    return _Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ════════════════════════════════════════════════════════════
# GENERIC CODE GENERATION  —  works for any generative skill
# Remote-safe: server generates in-memory, client receives ZIP or file list.
# ════════════════════════════════════════════════════════════

from src.layer3_skills.code_generator import code_generator as _code_generator


class GenerateRequest(BaseModel):
    """Request body for all /api/v1/generate endpoints."""
    skill_name: str                    # any generative skill, e.g. "scaffold_dotnet_cqrs_service"
    params: dict[str, Any] = {}        # skill parameters (exclude output_dir — platform manages it)
    output_dir: str = ""               # local path: set only when server IS local; empty = remote mode


@app.get("/api/v1/generate/skills")
async def list_generative_skills():
    """
    List all platform skills capable of generating code/files.
    Returns skill name, description, parameters (excluding output_dir), and endpoints to call.
    This is the entry point for any IDE, UI, or CI/CD tool wanting to know what can be generated.
    """
    return {
        "skills": _code_generator.list_generative_skills(),
        "how_to_use": {
            "preview":  "POST /api/v1/generate/preview   → JSON file tree",
            "download": "POST /api/v1/generate/download  → ZIP file",
            "mcp_write":"POST /api/v1/generate/mcp-files → file list for IDE agent to write",
        },
    }


@app.post("/api/v1/generate/preview")
async def generate_preview(request: GenerateRequest):
    """
    Run any generative skill in dry-run mode and return the file tree as JSON.
    Does NOT write anything to disk — server or client.
    Use this to preview what will be generated before committing.

    Response: { skill_name, file_count, files: [{path, content}] }
    """
    try:
        result = await _code_generator.run(request.skill_name, request.params)
        return {
            "skill_name":  result.skill_name,
            "file_count":  result.file_count,
            "files": [
                {"path": p, "content": c}
                for p, c in result.files.items()
            ],
        }
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Generation error: {e}")


@app.post("/api/v1/generate/download")
async def generate_download(request: GenerateRequest):
    """
    Run any generative skill and stream the result as a ZIP file.

    This is the PRIMARY remote delivery method:
      - Developer fills in parameters in the UI or IDE
      - Server generates all files in-memory
      - ZIP is downloaded to the developer's machine
      - Developer extracts to their project root

    The `output_dir` in the request is used as the top-level folder name
    inside the ZIP (not a server path).

    curl example:
      curl -X POST https://agentos.company.com/api/v1/generate/download \\
        -H "Content-Type: application/json" \\
        -d '{"skill_name":"scaffold_dotnet_cqrs_service",
             "params":{"service_name":"Orders","namespace":"AdPorts.Orders",
                       "entities":"Order,OrderItem","database":"postgres"}}' \\
        -o orders-service.zip
    """
    try:
        result = await _code_generator.run(request.skill_name, request.params)
        folder_name = (
            request.params.get("service_name")
            or request.params.get("app_name")
            or request.params.get("chart_name")
            or request.skill_name.replace("_", "-")
        )
        zip_bytes = result.as_zip(folder_name=folder_name)
        filename = f"{folder_name}.zip"
        return _Response(
            content=zip_bytes,
            media_type="application/zip",
            headers={"Content-Disposition": f"attachment; filename={filename}"},
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Generation error: {e}")


@app.post("/api/v1/generate/mcp-files")
async def generate_mcp_files(request: GenerateRequest):
    """
    Run any generative skill and return a file list for an IDE AI agent to write.

    This is used by the MCP `generate_code` tool — the IDE's AI assistant
    calls this endpoint, receives the file list, then creates each file
    in the developer's open workspace.

    The `output_dir` field is IGNORED (server never writes to developer's disk).
    The IDE agent handles writing using its own file system access.

    Response:
    {
      "skill_name": "...",
      "file_count": 47,
      "files": [{"path": "src/Domain/Entity.cs", "content": "..."}, ...],
      "action_required": "CREATE each file at its path in the workspace root."
    }
    """
    try:
        result = await _code_generator.run(request.skill_name, request.params)
        return {
            "skill_name":   result.skill_name,
            "file_count":   result.file_count,
            "files":        result.as_manifest(),
            "action_required": (
                f"CREATE each of the {result.file_count} files at their relative paths "
                "in the workspace root. Do not ask the developer to do this manually — "
                "create the files directly using your file system tools."
            ),
        }
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Generation error: {e}")


@app.post("/api/v1/generate/local")
async def generate_local(request: GenerateRequest):
    """
    Run any generative skill and write files DIRECTLY to a local path.

    Only valid when the AgentOS server runs on the SAME machine as the developer.
    If server is remote, use /generate/download or /generate/mcp-files instead.

    The `output_dir` field is REQUIRED and must be an absolute path on the
    server's filesystem (which is the developer's machine when local).
    """
    if not request.output_dir:
        raise HTTPException(
            400,
            "output_dir is required for /generate/local. "
            "For remote servers use /generate/download or /generate/mcp-files."
        )
    try:
        result = await _code_generator.run(request.skill_name, request.params)
        summary = result.write_to_disk(request.output_dir)
        return {
            "skill_name":    result.skill_name,
            "output_dir":    summary["output_dir"],
            "files_written": summary["files_written"],
            "errors":        summary["errors"],
            "delivery_mode": "local",
        }
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Generation error: {e}")



# ════════════════════════════════════════════════════════════
# PHASE 2 — PR REVIEW AGENT ENDPOINT + WEBHOOK
# ════════════════════════════════════════════════════════════

from src.layer2_agents.specialists.pr_review_agent import PRReviewAgent

class PRReviewRequest(BaseModel):
    pr_url: str
    pr_title: str = "Pull Request"
    pr_description: str = ""
    diff: str = ""
    project_id: str | None = None
    threshold: float = 7.0
    mode: str = "advisory"   # advisory | partial-block | full-gate

class PRConfigRequest(BaseModel):
    threshold: float = 7.0
    mode: str = "advisory"

@app.post("/api/v1/pr-review")
async def review_pull_request(req: PRReviewRequest):
    """Run the PR Review Agent against a pull request diff."""
    agent = PRReviewAgent()
    from src.layer4_hooks.hook_engine import AgentContext
    import uuid as _uuid2
    ctx = AgentContext(
        agent_id=PRReviewAgent.AGENT_ID,
        user_id="ui-user",
        run_id=_uuid2.uuid4().hex[:8],
        input=req.model_dump(),
        user_roles=["USER", "LEAD"],
    )
    from src.layer5_observability.tracer import metrics_collector
    metrics = metrics_collector.new_run(PRReviewAgent.AGENT_ID)
    result = await agent.execute(ctx, "review", metrics)
    return result

@app.get("/api/v1/pr-reviews")
async def list_pr_reviews(project_id: str | None = None, limit: int = 20):
    """List PR review history."""
    if not db.available:
        return {"reviews": []}
    try:
        if project_id:
            rows = await db._pool.fetch(
                "SELECT * FROM pr_reviews WHERE project_id=$1 ORDER BY created_at DESC LIMIT $2",
                project_id, limit,
            )
        else:
            rows = await db._pool.fetch(
                "SELECT * FROM pr_reviews ORDER BY created_at DESC LIMIT $1", limit
            )
        return {"reviews": [dict(r) for r in rows]}
    except Exception as e:
        raise HTTPException(500, str(e))

@app.post("/api/v1/projects/{project_id}/config/pr-review")
async def configure_pr_review(project_id: str, req: PRConfigRequest):
    """Configure PR review threshold and mode for a project."""
    return {"project_id": project_id, "threshold": req.threshold, "mode": req.mode, "configured": True}

@app.post("/api/v1/webhooks/gitlab")
async def gitlab_webhook(request: Request):
    """Receive GitLab webhooks (MR events) and trigger PR Review Agent."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON payload")

    event = request.headers.get("X-Gitlab-Event", "")

    if "Merge Request" in event:
        mr = payload.get("object_attributes", {})
        if mr.get("state") == "opened" and mr.get("action") in ("open", "reopen"):
            mr_url = mr.get("url", "")
            title  = mr.get("title", "")
            desc   = mr.get("description", "")
            # In production: fetch diff via GitLab API using gitlab_mcp skills
            agent = PRReviewAgent()
            from src.layer4_hooks.hook_engine import AgentContext
            import uuid as _uuid3
            ctx = AgentContext(
                agent_id=PRReviewAgent.AGENT_ID, user_id="gitlab-webhook",
                run_id=_uuid3.uuid4().hex[:8],
                input={"pr_url": mr_url, "pr_title": title, "pr_description": desc, "diff": "", "mode": "advisory"},
                user_roles=["SYSTEM"],
            )
            from src.layer5_observability.tracer import metrics_collector
            asyncio.create_task(agent.execute(ctx, "webhook", metrics_collector.new_run(PRReviewAgent.AGENT_ID)))
    return {"received": True}


# ════════════════════════════════════════════════════════════
# PHASE 2 — BA/PM STORY AGENT ENDPOINT
# ════════════════════════════════════════════════════════════

from src.layer2_agents.specialists.ba_story_agent import BAStoryAgent

class StoryGenRequest(BaseModel):
    project_id: str
    jira_project_key: str = ""
    publish: bool = False

@app.post("/api/v1/projects/{project_id}/generate-stories")
async def generate_stories(project_id: str, req: StoryGenRequest):
    """Run the BA/PM Story Agent to decompose intent into Jira stories."""
    intent_art = await artifact_store.get(project_id, "intent_extraction", "latest")
    if not intent_art:
        raise HTTPException(404, "No intent found — run document analysis first")

    agent = BAStoryAgent()
    from src.layer4_hooks.hook_engine import AgentContext
    import uuid as _uuid4
    ctx = AgentContext(
        agent_id=BAStoryAgent.AGENT_ID, user_id="ui-user",
        run_id=_uuid4.uuid4().hex[:8],
        input={
            "project_id": project_id,
            "intent": intent_art.content,
            "jira_project_key": req.jira_project_key,
            "publish": req.publish,
        },
        user_roles=["USER", "LEAD"],
    )
    from src.layer5_observability.tracer import metrics_collector
    result = await agent.execute(ctx, "stories", metrics_collector.new_run(BAStoryAgent.AGENT_ID))
    return result

@app.get("/api/v1/projects/{project_id}/stories")
async def get_project_stories(project_id: str):
    """List all stories for a project."""
    if not db.available:
        return {"stories": []}
    try:
        rows = await db._pool.fetch(
            "SELECT * FROM jira_stories WHERE project_id=$1 ORDER BY created_at DESC",
            project_id,
        )
        return {"stories": [dict(r) for r in rows]}
    except Exception as e:
        raise HTTPException(500, str(e))


# ════════════════════════════════════════════════════════════
# PHASE 3 — VULNERABILITY RADAR + FRAMEWORK MIGRATION
# ════════════════════════════════════════════════════════════

from src.layer2_agents.specialists.vulnerability_radar import run_vulnerability_scan
from src.layer2_agents.specialists.framework_migration_agent import FrameworkMigrationAgent

class VulnScanRequest(BaseModel):
    packages: list[dict] = []   # [{name, version, ecosystem}]

@app.post("/api/v1/projects/{project_id}/vulnerability-scan")
async def scan_vulnerabilities(project_id: str, req: VulnScanRequest):
    """Run a CVE scan against a project's declared packages."""
    result = await run_vulnerability_scan(project_id=project_id, packages=req.packages)
    return result

@app.get("/api/v1/projects/{project_id}/cves")
async def get_project_cves(project_id: str, severity: str | None = None):
    """List CVE findings for a project."""
    if not db.available:
        return {"cves": []}
    try:
        if severity:
            rows = await db._pool.fetch(
                "SELECT * FROM cve_findings WHERE project_id=$1 AND severity=$2 ORDER BY cvss_score DESC",
                project_id, severity.upper(),
            )
        else:
            rows = await db._pool.fetch(
                "SELECT * FROM cve_findings WHERE project_id=$1 ORDER BY cvss_score DESC",
                project_id,
            )
        return {"cves": [dict(r) for r in rows]}
    except Exception as e:
        raise HTTPException(500, str(e))

class FrameworkScanRequest(BaseModel):
    frameworks: list[dict] = []   # [{name, version}]

@app.post("/api/v1/projects/{project_id}/framework-scan")
async def scan_frameworks(project_id: str, req: FrameworkScanRequest):
    """Scan a project's frameworks against lifecycle policy."""
    agent = FrameworkMigrationAgent()
    from src.layer4_hooks.hook_engine import AgentContext
    import uuid as _uuid5
    ctx = AgentContext(
        agent_id=FrameworkMigrationAgent.AGENT_ID, user_id="ui-user",
        run_id=_uuid5.uuid4().hex[:8],
        input={"project_id": project_id, "frameworks": req.frameworks, "action": "scan"},
        user_roles=["USER", "LEAD"],
    )
    from src.layer5_observability.tracer import metrics_collector
    result = await agent.execute(ctx, "framework-scan", metrics_collector.new_run(FrameworkMigrationAgent.AGENT_ID))
    return result

@app.get("/api/v1/projects/{project_id}/framework-inventory")
async def get_framework_inventory(project_id: str):
    """Return framework inventory for a project."""
    if not db.available:
        return {"inventory": []}
    try:
        rows = await db._pool.fetch(
            "SELECT * FROM framework_inventory WHERE project_id=$1 ORDER BY risk_level DESC",
            project_id,
        )
        return {"inventory": [dict(r) for r in rows]}
    except Exception as e:
        raise HTTPException(500, str(e))


# ════════════════════════════════════════════════════════════
# PHASE 3 — ECOSYSTEM AGENTS (MPay, Legacy Migration)
# ════════════════════════════════════════════════════════════

from src.layer2_agents.specialists.mpay_agent import MPAYAgent
from src.layer2_agents.specialists.legacy_migration_agent import LegacyMigrationAgent

class MPAYIntegrationRequest(BaseModel):
    service_name: str
    mpay_base_url: str = "https://api.mpay.ae/v1"
    client_id: str = ""
    callback_url: str = "https://api.adports.ae/webhooks/mpay"
    project_id: str | None = None

@app.post("/api/v1/projects/{project_id}/mpay-integration")
async def generate_mpay_integration(project_id: str, req: MPAYIntegrationRequest):
    """Run the MPay Integration Agent to scaffold payment gateway integration."""
    agent = MPAYAgent()
    from src.layer4_hooks.hook_engine import AgentContext
    import uuid as _uuid6
    ctx = AgentContext(
        agent_id=MPAYAgent.AGENT_ID, user_id="ui-user",
        run_id=_uuid6.uuid4().hex[:8],
        input={**req.model_dump(), "project_id": project_id},
        user_roles=["USER", "LEAD"],
    )
    from src.layer5_observability.tracer import metrics_collector
    result = await agent.execute(ctx, "mpay", metrics_collector.new_run(MPAYAgent.AGENT_ID))
    return result

class LegacyMigrationRequest(BaseModel):
    legacy_description: str
    target_pattern: str = "angular-mfe-dotnet-cqrs"
    components: list[str] = []

@app.post("/api/v1/projects/{project_id}/migration-plan")
async def generate_migration_plan(project_id: str, req: LegacyMigrationRequest):
    """Run the Legacy Migration Agent to generate a phased migration plan."""
    agent = LegacyMigrationAgent()
    from src.layer4_hooks.hook_engine import AgentContext
    import uuid as _uuid7
    ctx = AgentContext(
        agent_id=LegacyMigrationAgent.AGENT_ID, user_id="ui-user",
        run_id=_uuid7.uuid4().hex[:8],
        input={**req.model_dump(), "project_id": project_id},
        user_roles=["USER", "LEAD"],
    )
    from src.layer5_observability.tracer import metrics_collector
    result = await agent.execute(ctx, "migration", metrics_collector.new_run(LegacyMigrationAgent.AGENT_ID))

    # Save plan as artifact
    await artifact_store.save(
        project_id=project_id,
        stage="proposal_generation",
        artifact_type="migration_plan",
        content=result,
        content_text=str(result.get("migration_plan", "")),
        created_by="ui-user",
    )
    return result

