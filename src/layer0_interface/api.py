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

# Bootstrap skill registration
from src.layer3_skills import builtin_skills, custom_skills, dotnet_skills  # noqa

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
    Events are emitted as they happen, not simulated with sleep delays.
    """
    async def event_stream():
        def send(event: str, data: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"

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
            })

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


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
async def store_test_skill(name: str, arguments: dict = {}):
    """Execute a skill directly with provided arguments (test sandbox)."""
    from src.layer3_skills.registry import skill_registry
    sk = skill_registry.get(name)
    if not sk:
        raise HTTPException(404, f"Skill '{name}' not found in registry")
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
# CONNECTORS — CRUD + test
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/connectors")
async def list_connectors():
    return {"connectors": connector_manager.list()}


@app.post("/api/v1/connectors")
async def create_connector(req: ConnectorCreateRequest):
    cfg = await connector_manager.add(
        name=req.name, type_=req.type, base_url=req.base_url,
        auth_type=req.auth_type, credentials=req.credentials,
        headers=req.headers, timeout_s=req.timeout_s,
    )
    return cfg.to_dict(redact=True)


@app.get("/api/v1/connectors/{connector_id}/test")
async def test_connector(connector_id: str):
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

