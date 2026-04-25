"""
layer1_orchestration/workflow_engine.py

Deterministic state machine for the AI Portal project pipeline.

Replaces free-form LLM loops with typed, auditable state transitions.
Every project flows through well-defined stages with explicit guards.

Stages
──────
  intent_extraction  → standards_retrieval → proposal_generation →
  human_review → delegation → parallel_execution → consolidation → handover

Each stage persists to Postgres so the pipeline survives server restarts.
"""
from __future__ import annotations
import asyncio
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer6_infrastructure.db import db
from src.layer6_infrastructure.cache import cache


# ─────────────────────────────────────────────────────────────────────────────
# Stage definitions
# ─────────────────────────────────────────────────────────────────────────────

PIPELINE_STAGES = [
    "intent_extraction",     # BRD/HLD uploaded → structured intent extracted
    "standards_retrieval",   # Skill/spec/instruction agents queried
    "proposal_generation",   # Architecture proposal drafted by orchestrator
    "human_review",          # Tech lead approves / requests changes
    "delegation",            # Work packages sent to specialist agents
    "parallel_execution",    # Specialists run concurrently
    "consolidation",         # Results collected, validated against specs
    "handover",              # Artifact bundle published to team
]

TERMINAL_STAGES = {"handover", "cancelled"}
REVIEW_REQUIRED = {"human_review"}


@dataclass
class WorkflowState:
    project_id: str
    current_stage: str
    status: str                         # pending | running | awaiting_review | approved | failed | done
    version: int
    entered_at: float
    approved_by: str | None = None
    error: str | None = None
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "project_id": self.project_id,
            "current_stage": self.current_stage,
            "status": self.status,
            "version": self.version,
            "entered_at": self.entered_at,
            "approved_by": self.approved_by,
            "error": self.error,
            "metadata": self.metadata,
        }


@dataclass
class AgentTask:
    """A unit of work dispatched to a specialist agent."""
    task_id: str
    agent_name: str
    project_id: str
    stage: str
    payload: dict
    dependencies: list[str]             # task_ids that must complete first
    status: str = "pending"             # pending | running | done | failed
    result: dict = field(default_factory=dict)
    started_at: float = 0.0
    finished_at: float = 0.0

    def to_dict(self) -> dict:
        return {
            "task_id": self.task_id,
            "agent_name": self.agent_name,
            "project_id": self.project_id,
            "stage": self.stage,
            "payload": self.payload,
            "dependencies": self.dependencies,
            "status": self.status,
            "result": self.result,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


# ─────────────────────────────────────────────────────────────────────────────
# WorkflowEngine
# ─────────────────────────────────────────────────────────────────────────────

class WorkflowEngine:
    """
    Manages project lifecycle transitions.

    The engine does NOT contain business logic — it only manages stage
    transitions, persists state, and fires registered stage handlers.
    Business logic lives in DocumentIntelligenceEngine, specialist agents, etc.
    """

    def __init__(self):
        self._handlers: dict[str, Callable] = {}  # stage → async handler fn
        self._running: dict[str, list[AgentTask]] = {}  # project_id → tasks

    # ── Handler registration ──────────────────────────────────────────────────

    def on_stage(self, stage: str):
        """Decorator to register a handler that runs when a stage becomes active."""
        def decorator(fn: Callable) -> Callable:
            self._handlers[stage] = fn
            return fn
        return decorator

    # ── Project initialization ────────────────────────────────────────────────

    async def initialize_project(self, project_id: str, created_by: str = "system") -> WorkflowState:
        """Create the first stage record for a new project."""
        state = WorkflowState(
            project_id=project_id,
            current_stage="intent_extraction",
            status="running",
            version=1,
            entered_at=time.time(),
        )
        await self._persist_stage(project_id, "intent_extraction", "running", 1, created_by)
        await self._cache_state(state)
        return state

    # ── Stage transitions ─────────────────────────────────────────────────────

    async def advance(
        self,
        project_id: str,
        approved_by: str = "system",
        metadata: dict | None = None,
    ) -> WorkflowState:
        """
        Advance a project to the next pipeline stage.
        Called after a stage completes or after human approval.
        """
        state = await self.get_state(project_id)
        if not state:
            raise ValueError(f"No workflow state for project {project_id}")

        if state.current_stage in TERMINAL_STAGES:
            return state

        current_idx = PIPELINE_STAGES.index(state.current_stage) if state.current_stage in PIPELINE_STAGES else -1
        if current_idx == -1 or current_idx >= len(PIPELINE_STAGES) - 1:
            next_stage = "handover"
        else:
            next_stage = PIPELINE_STAGES[current_idx + 1]

        return await self.transition(project_id, next_stage, approved_by, metadata)

    async def transition(
        self,
        project_id: str,
        new_stage: str,
        triggered_by: str = "system",
        metadata: dict | None = None,
    ) -> WorkflowState:
        """Force transition to a specific stage."""
        now = time.time()

        # Mark current stage as approved in DB
        if db.available:
            try:
                await db._pool.execute(
                    """UPDATE project_stages SET status='approved', updated_at=$1
                       WHERE project_id=$2 AND status IN ('running','awaiting_review')""",
                    now, project_id,
                )
                await db._pool.execute(
                    """UPDATE projects SET current_stage=$1, updated_at=$2 WHERE id=$3""",
                    new_stage, now, project_id,
                )
            except Exception as e:
                print(f"  [Workflow] DB transition error: {e}")

        status = "awaiting_review" if new_stage in REVIEW_REQUIRED else "running"
        version = await self._next_version(project_id)
        state = WorkflowState(
            project_id=project_id,
            current_stage=new_stage,
            status=status,
            version=version,
            entered_at=now,
            approved_by=triggered_by if new_stage not in REVIEW_REQUIRED else None,
            metadata=metadata or {},
        )

        await self._persist_stage(project_id, new_stage, status, version, triggered_by)
        await self._cache_state(state)

        # Fire handler if registered
        handler = self._handlers.get(new_stage)
        if handler and status != "awaiting_review":
            asyncio.create_task(self._run_handler(handler, project_id, state))

        print(f"  [Workflow] {project_id}: → {new_stage} ({status})")
        return state

    async def approve(self, project_id: str, approved_by: str, comment: str = "") -> WorkflowState:
        """Human approval — advances the project from human_review."""
        state = await self.get_state(project_id)
        if not state:
            raise ValueError(f"No workflow state for project {project_id}")
        return await self.advance(project_id, approved_by=approved_by, metadata={"approval_comment": comment})

    async def reject(self, project_id: str, rejected_by: str, comment: str = "") -> WorkflowState:
        """Reject current stage — revert to previous stage."""
        state = await self.get_state(project_id)
        if not state:
            raise ValueError("No workflow state found")

        current_idx = PIPELINE_STAGES.index(state.current_stage) if state.current_stage in PIPELINE_STAGES else 0
        prev_stage = PIPELINE_STAGES[max(0, current_idx - 1)]

        return await self.transition(
            project_id, prev_stage, rejected_by,
            metadata={"rejection_comment": comment, "rejected_from": state.current_stage},
        )

    async def fail(self, project_id: str, error: str) -> None:
        """Mark a project as failed."""
        now = time.time()
        if db.available:
            try:
                await db._pool.execute(
                    "UPDATE projects SET status='failed', updated_at=$1 WHERE id=$2",
                    now, project_id,
                )
            except Exception:
                pass

    # ── Parallel task fan-out (for parallel_execution stage) ──────────────────

    async def fan_out(
        self,
        project_id: str,
        agent_tasks: list[dict],   # [{agent_name, payload, dependencies}]
    ) -> list[AgentTask]:
        """
        Dispatch multiple agent tasks with dependency tracking.
        Tasks with no dependencies start immediately.
        Tasks with dependencies wait for their prerequisites.
        """
        tasks = [
            AgentTask(
                task_id=uuid.uuid4().hex[:8],
                agent_name=t["agent_name"],
                project_id=project_id,
                stage="parallel_execution",
                payload=t.get("payload", {}),
                dependencies=t.get("dependencies", []),
            )
            for t in agent_tasks
        ]
        self._running[project_id] = tasks

        # Start tasks with no dependencies
        for task in tasks:
            if not task.dependencies:
                asyncio.create_task(self._run_task(task, tasks))

        return tasks

    async def _run_task(self, task: AgentTask, all_tasks: list[AgentTask]):
        """Wait for dependencies, then execute."""
        # Wait for all dependencies
        while True:
            deps_done = all(
                t.status == "done"
                for t in all_tasks
                if t.task_id in task.dependencies
            )
            if deps_done:
                break
            # Check for dependency failures
            deps_failed = any(
                t.status == "failed"
                for t in all_tasks
                if t.task_id in task.dependencies
            )
            if deps_failed:
                task.status = "failed"
                task.result = {"error": "A dependency task failed"}
                return
            await asyncio.sleep(0.5)

        task.status = "running"
        task.started_at = time.time()

        # In a full implementation, this calls the actual specialist agent.
        # For now, emit a structured placeholder result.
        try:
            handler = self._handlers.get(f"agent:{task.agent_name}")
            if handler:
                task.result = await handler(task.project_id, task.payload)
            else:
                task.result = {
                    "agent": task.agent_name,
                    "status": "completed",
                    "note": f"{task.agent_name} executed (handler not yet registered)",
                }
            task.status = "done"
        except Exception as e:
            task.status = "failed"
            task.result = {"error": str(e)}
        finally:
            task.finished_at = time.time()

        # Unblock tasks that were waiting on this one
        for other in self._running.get(task.project_id, []):
            if task.task_id in other.dependencies and other.status == "pending":
                asyncio.create_task(self._run_task(other, self._running[task.project_id]))

    def get_task_status(self, project_id: str) -> list[dict]:
        return [t.to_dict() for t in self._running.get(project_id, [])]

    # ── State persistence ─────────────────────────────────────────────────────

    async def get_state(self, project_id: str) -> WorkflowState | None:
        # Try Redis cache first
        if cache.available:
            try:
                raw = await cache._redis.get(f"workflow:{project_id}")
                if raw:
                    d = json.loads(raw)
                    return WorkflowState(**d)
            except Exception:
                pass

        # Fallback to Postgres
        if not db.available:
            return None
        try:
            row = await db._pool.fetchrow(
                "SELECT current_stage, status FROM projects WHERE id=$1", project_id
            )
            if not row:
                return None
            stage_row = await db._pool.fetchrow(
                """SELECT version, entered_by, created_at FROM project_stages
                   WHERE project_id=$1 ORDER BY id DESC LIMIT 1""",
                project_id,
            )
            return WorkflowState(
                project_id=project_id,
                current_stage=row["current_stage"],
                status=row["status"],
                version=stage_row["version"] if stage_row else 1,
                entered_at=stage_row["created_at"] if stage_row else time.time(),
                approved_by=stage_row["entered_by"] if stage_row else None,
            )
        except Exception as e:
            print(f"  [Workflow] get_state error: {e}")
            return None

    async def get_all_stages(self, project_id: str) -> list[dict]:
        """Return all stage records for a project (for the timeline UI)."""
        if not db.available:
            return []
        try:
            rows = await db._pool.fetch(
                """SELECT id, stage_name, status, version, entered_by, created_at, updated_at
                   FROM project_stages WHERE project_id=$1 ORDER BY id ASC""",
                project_id,
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    async def _persist_stage(
        self, project_id: str, stage_name: str, status: str, version: int, entered_by: str
    ):
        if not db.available:
            return
        try:
            now = time.time()
            await db._pool.execute(
                """INSERT INTO project_stages (project_id, stage_name, status, version, entered_by, created_at, updated_at)
                   VALUES ($1,$2,$3,$4,$5,$6,$6)""",
                project_id, stage_name, status, version, entered_by, now,
            )
        except Exception as e:
            print(f"  [Workflow] _persist_stage error: {e}")

    async def _next_version(self, project_id: str) -> int:
        if not db.available:
            return 1
        try:
            row = await db._pool.fetchrow(
                "SELECT COALESCE(MAX(version),0)+1 AS v FROM project_stages WHERE project_id=$1",
                project_id,
            )
            return row["v"] if row else 1
        except Exception:
            return 1

    async def _cache_state(self, state: WorkflowState):
        if cache.available:
            try:
                await cache._redis.set(
                    f"workflow:{state.project_id}",
                    json.dumps(state.to_dict()),
                    ex=86_400,
                )
            except Exception:
                pass

    async def _run_handler(self, handler, project_id: str, state: WorkflowState):
        try:
            await handler(project_id, state)
        except Exception as e:
            print(f"  [Workflow] Stage handler error for {state.current_stage}: {e}")
            await self.fail(project_id, str(e))


# Singleton
workflow_engine = WorkflowEngine()
