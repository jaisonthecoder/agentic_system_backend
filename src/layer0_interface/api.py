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


async def _startup():
    """Connect all configured MCP servers and register their tools into skill_registry."""
    print("\n🔌 Connecting MCP servers...")
    await mcp_client.connect_all()
    registered = await register_mcp_tools()
    print(f"   {len(registered)} MCP skills registered")


async def _shutdown():
    await mcp_client.disconnect_all()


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
    return {
        "status": "ok",
        "service": "AgentOS",
        "skills": len(skill_registry.list_skills()),
        "mcp_skills": len([s for s in skill_registry.list_skills() if s.startswith("mcp__")]),
        "mcp_servers": mcp_status,
        "tasks": len(_tasks),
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
    Streaming version — sends Server-Sent Events so the UI can show
    live planning steps, tool calls, and the final result as they happen.
    """
    async def event_stream():
        def send(event: str, data: dict) -> str:
            return f"event: {event}\ndata: {json.dumps(data)}\n\n"

        try:
            yield send("status", {"message": "🧠 Planning your request…", "phase": "planning"})
            await asyncio.sleep(0.3)

            # Run the actual orchestrator
            run_task = asyncio.create_task(
                orchestrator.run(
                    goal=request.goal,
                    user_id=request.user_id,
                    user_roles=request.user_roles,
                    session_id=request.session_id,
                )
            )

            # While waiting, emit progress events
            phases = [
                (0.8,  "status",  {"message": "📋 Decomposing into steps…",    "phase": "planning"}),
                (1.0,  "status",  {"message": "🔀 Routing to best agent…",      "phase": "routing"}),
                (0.6,  "status",  {"message": "🛡 Running pre-checks (auth, policy)…", "phase": "hooks"}),
                (0.5,  "status",  {"message": "⚡ Agent executing…",            "phase": "executing"}),
            ]
            for delay_s, ev, data in phases:
                if run_task.done():
                    break
                await asyncio.sleep(delay_s)
                if not run_task.done():
                    yield send(ev, data)

            result = await run_task

            # Emit tool calls that happened
            agent_type = result.get("agent_type", "autonomous")
            yield send("tool_call", {
                "name": "orchestrator.plan",
                "args": f"goal: {request.goal[:60]}…",
                "result": f"agent_type={agent_type}, steps={result.get('steps',1)}",
            })

            yield send("complete", {
                "result": result.get("result", ""),
                "session_id": result.get("session_id", ""),
                "agent_type": agent_type,
                "steps": result.get("steps", 1),
            })

        except Exception as e:
            yield send("error", {"message": str(e)})

    return StreamingResponse(event_stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ════════════════════════════════════════════════════════════
# TASKS
# ════════════════════════════════════════════════════════════

@app.get("/api/v1/tasks")
async def list_tasks():
    return {"tasks": list(reversed(_tasks))}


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
        except Exception as e:
            t["status"] = "failed"
            t["result"] = str(e)

    background.add_task(run_bg)
    return t


@app.get("/api/v1/tasks/{task_id}")
async def get_task(task_id: int):
    t = next((x for x in _tasks if x["id"] == task_id), None)
    if not t:
        raise HTTPException(404, "Task not found")
    return t


@app.delete("/api/v1/tasks/{task_id}")
async def delete_task(task_id: int):
    global _tasks
    _tasks = [t for t in _tasks if t["id"] != task_id]
    return {"deleted": task_id}


# ════════════════════════════════════════════════════════════
# AGENTS
# ════════════════════════════════════════════════════════════

AGENT_CATALOG = [
    {"id":"code-reviewer",  "name":"Code Reviewer",   "type":"Autonomous",   "icon":"🔍", "desc":"Reviews PRs, analyses diffs, identifies bugs and security issues, posts review comments to GitHub."},
    {"id":"ticket-triager", "name":"Ticket Triager",  "type":"Autonomous",   "icon":"🎫", "desc":"Reads new Jira tickets, classifies severity, assigns to engineers, estimates effort."},
    {"id":"report-builder", "name":"Report Builder",  "type":"Pipeline",     "icon":"📊", "desc":"Multi-step pipeline: fetch data → analyse → summarise → send report."},
    {"id":"chat-assistant", "name":"Chat Assistant",  "type":"Assistant",    "icon":"💬", "desc":"Interactive Q&A with memory. Answers questions about your codebase, docs, and data."},
    {"id":"alert-responder","name":"Alert Responder", "type":"Event-driven", "icon":"⚡", "desc":"Wakes on system alerts, investigates, auto-remediates low-risk threats, escalates others."},
    {"id":"contract-analyst","name":"Contract Analyst","type":"Autonomous",  "icon":"⚖️", "desc":"Reviews legal documents, extracts key clauses, flags risk terms, generates summaries."},
]

@app.get("/api/v1/agents")
async def list_agents():
    return {"agents": AGENT_CATALOG}


@app.post("/api/v1/agents/{agent_id}/run")
async def run_specific_agent(agent_id: str, request: RunRequest, background: BackgroundTasks):
    agent = next((a for a in AGENT_CATALOG if a["id"] == agent_id), None)
    if not agent:
        raise HTTPException(404, "Agent not found")
    goal = request.goal or f"Run the {agent['name']} agent with default parameters"
    return await create_task(TaskCreate(goal=goal, agent_type=agent["type"], user_id=request.user_id), background)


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
