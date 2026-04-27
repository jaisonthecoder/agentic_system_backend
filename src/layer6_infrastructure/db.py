"""
layer6_infrastructure/db.py

Postgres persistent store — durable cold storage for sessions, tasks,
and agent-run audit trail.

Uses asyncpg (pure-async, zero-ORM) for maximum performance.
Gracefully degrades to no-op when Postgres is not available (dev mode).

Schema
──────
  sessions    — conversation context & variable store (upserted on every turn)
  tasks       — background task records with full lifecycle status
  agent_runs  — immutable audit trail for every agent execution

Architecture: Hot-Cold Dual Store
──────────────────────────────────
  ┌──────────────┐      hot (ms)      ┌──────────────────┐
  │   Redis       │ ◄──────────────── │  ContextManager  │
  │  (24 h TTL)  │                    │  PersistentStore  │
  └──────────────┘                    └──────────────────┘
  ┌──────────────┐      cold (s)              │
  │  Postgres    │ ◄──────────────────────────┘
  │  (forever)   │
  └──────────────┘

Configure via .env:
  POSTGRES_URL=postgresql://user:pass@localhost:5432/agentdb
"""
from __future__ import annotations
import json
import time
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


# ─────────────────────────────────────────────────────────────────────────────
# Schema SQL
# ─────────────────────────────────────────────────────────────────────────────

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT        PRIMARY KEY,
    history     JSONB       NOT NULL DEFAULT '[]',
    variables   JSONB       NOT NULL DEFAULT '{}',
    run_ids     JSONB       NOT NULL DEFAULT '[]',
    created_at  FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at  FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS tasks (
    id          SERIAL      PRIMARY KEY,
    goal        TEXT        NOT NULL,
    agent_type  TEXT        NOT NULL DEFAULT 'auto',
    schedule    TEXT        NOT NULL DEFAULT 'now',
    status      TEXT        NOT NULL DEFAULT 'running',
    result      TEXT,
    session_id  TEXT,
    user_id     TEXT        NOT NULL DEFAULT 'system',
    created_at  TEXT        NOT NULL,
    updated_at  FLOAT       DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS agent_runs (
    run_id      TEXT        PRIMARY KEY,
    session_id  TEXT,
    agent_type  TEXT,
    goal        TEXT,
    result      TEXT,
    steps       INT         DEFAULT 0,
    eval_score  FLOAT,
    cost_usd    FLOAT       DEFAULT 0,
    latency_ms  FLOAT,
    success     BOOLEAN     DEFAULT TRUE,
    created_at  FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS skill_catalog (
    name            TEXT        PRIMARY KEY,
    description     TEXT        NOT NULL DEFAULT '',
    category        TEXT        NOT NULL DEFAULT 'custom',
    source_type     TEXT        NOT NULL DEFAULT 'python',
    icon            TEXT        NOT NULL DEFAULT '⚙️',
    version         TEXT        NOT NULL DEFAULT '1.0.0',
    status          TEXT        NOT NULL DEFAULT 'active',
    connector_id    TEXT,
    group_id        TEXT,
    tags            JSONB       NOT NULL DEFAULT '[]',
    parameters      JSONB       NOT NULL DEFAULT '[]',
    implementation  JSONB       NOT NULL DEFAULT '{}',
    install_count   INT         NOT NULL DEFAULT 0,
    created_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS skill_groups (
    id              TEXT        PRIMARY KEY,
    label           TEXT        NOT NULL,
    icon            TEXT        NOT NULL DEFAULT '⚙️',
    description     TEXT        NOT NULL DEFAULT '',
    category        TEXT        NOT NULL DEFAULT 'custom',
    connector_type  TEXT        NOT NULL DEFAULT '',
    members         JSONB       NOT NULL DEFAULT '[]',
    tags            JSONB       NOT NULL DEFAULT '[]',
    source          TEXT        NOT NULL DEFAULT 'python',
    version         TEXT        NOT NULL DEFAULT '1.0.0',
    created_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS connectors (
    id              TEXT        PRIMARY KEY,
    name            TEXT        NOT NULL,
    type            TEXT        NOT NULL DEFAULT 'rest',
    base_url        TEXT        NOT NULL DEFAULT '',
    auth_type       TEXT        NOT NULL DEFAULT 'none',
    credentials_enc TEXT        NOT NULL DEFAULT '',
    headers         JSONB       NOT NULL DEFAULT '{}',
    timeout_s       INT         NOT NULL DEFAULT 30,
    status          TEXT        NOT NULL DEFAULT 'untested',
    error_msg       TEXT        NOT NULL DEFAULT '',
    created_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE INDEX IF NOT EXISTS idx_tasks_status     ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_user       ON tasks (user_id);
CREATE INDEX IF NOT EXISTS idx_tasks_updated    ON tasks (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_session     ON agent_runs (session_id);
CREATE INDEX IF NOT EXISTS idx_runs_created     ON agent_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions (updated_at DESC);
CREATE TABLE IF NOT EXISTS agents (
    id              TEXT        PRIMARY KEY,
    name            TEXT        NOT NULL,
    archetype       TEXT        NOT NULL DEFAULT 'autonomous',
    icon            TEXT        NOT NULL DEFAULT '🤖',
    description     TEXT        NOT NULL DEFAULT '',
    system_prompt   TEXT        NOT NULL DEFAULT '',
    allowed_skills  JSONB       NOT NULL DEFAULT '[]',
    max_iterations  INT         NOT NULL DEFAULT 10,
    max_cost_usd    FLOAT       NOT NULL DEFAULT 0.50,
    tags            JSONB       NOT NULL DEFAULT '[]',
    is_active       BOOLEAN     NOT NULL DEFAULT TRUE,
    pipeline_steps  JSONB       NOT NULL DEFAULT '[]',
    event_triggers  JSONB       NOT NULL DEFAULT '[]',
    created_by      TEXT        NOT NULL DEFAULT 'system',
    created_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE INDEX IF NOT EXISTS idx_catalog_source   ON skill_catalog (source_type);
CREATE INDEX IF NOT EXISTS idx_catalog_category ON skill_catalog (category);
CREATE INDEX IF NOT EXISTS idx_agents_active    ON agents (is_active);

-- ═══════════════════════════════════════════════════════════════════
-- PHASE 2 — USER FEEDBACK (linked to Langfuse traces)
-- ═══════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS user_feedback (
    id                TEXT    PRIMARY KEY,
    session_id        TEXT    NOT NULL DEFAULT '',
    trace_id          TEXT    NOT NULL DEFAULT '',
    score             INT     NOT NULL,
    normalised_score  FLOAT   NOT NULL DEFAULT 0,
    thumbs            TEXT    NOT NULL DEFAULT 'none',
    tags              JSONB   NOT NULL DEFAULT '[]',
    comment           TEXT    NOT NULL DEFAULT '',
    agent_type        TEXT    NOT NULL DEFAULT '',
    created_at        FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);
CREATE INDEX IF NOT EXISTS idx_feedback_session ON user_feedback (session_id);
CREATE INDEX IF NOT EXISTS idx_feedback_agent   ON user_feedback (agent_type);
CREATE INDEX IF NOT EXISTS idx_feedback_created ON user_feedback (created_at DESC);

-- ═══════════════════════════════════════════════════════════════════
-- PHASE 10 — DEVELOPER CODING STANDARDS
-- ═══════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS coding_standards (
    id          TEXT    PRIMARY KEY,
    name        TEXT    NOT NULL,
    description TEXT    NOT NULL DEFAULT '',
    language    TEXT    NOT NULL DEFAULT 'any',
    rule        TEXT    NOT NULL,
    severity    TEXT    NOT NULL DEFAULT 'required',
    created_at  FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);
CREATE INDEX IF NOT EXISTS idx_standards_language ON coding_standards (language);

-- ═══════════════════════════════════════════════════════════════════
-- PHASE 1 — AI PORTAL PROJECT & ARTIFACT TABLES
-- ═══════════════════════════════════════════════════════════════════

CREATE TABLE IF NOT EXISTS projects (
    id               TEXT    PRIMARY KEY,
    name             TEXT    NOT NULL,
    description      TEXT    NOT NULL DEFAULT '',
    pattern          TEXT    NOT NULL DEFAULT '',
    team             TEXT    NOT NULL DEFAULT '',
    compliance_scope JSONB   NOT NULL DEFAULT '[]',
    tech_stack       JSONB   NOT NULL DEFAULT '[]',
    current_stage    TEXT    NOT NULL DEFAULT 'intent_extraction',
    status           TEXT    NOT NULL DEFAULT 'active',
    created_by       TEXT    NOT NULL DEFAULT 'system',
    created_at       FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at       FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS project_stages (
    id           SERIAL  PRIMARY KEY,
    project_id   TEXT    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    stage_name   TEXT    NOT NULL,
    status       TEXT    NOT NULL DEFAULT 'pending',
    version      INT     NOT NULL DEFAULT 1,
    entered_by   TEXT    NOT NULL DEFAULT 'system',
    created_at   FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at   FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS project_artifacts (
    id             TEXT    PRIMARY KEY,
    project_id     TEXT    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    stage_id       INT     REFERENCES project_stages(id),
    artifact_type  TEXT    NOT NULL,
    filename       TEXT    NOT NULL DEFAULT '',
    content        JSONB   NOT NULL DEFAULT '{}',
    content_text   TEXT    NOT NULL DEFAULT '',
    version        INT     NOT NULL DEFAULT 1,
    content_hash   TEXT    NOT NULL DEFAULT '',
    created_by     TEXT    NOT NULL DEFAULT 'system',
    created_at     FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS artifact_approvals (
    id            SERIAL  PRIMARY KEY,
    artifact_id   TEXT    NOT NULL REFERENCES project_artifacts(id) ON DELETE CASCADE,
    approver_id   TEXT    NOT NULL,
    decision      TEXT    NOT NULL,
    comment       TEXT    NOT NULL DEFAULT '',
    created_at    FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS review_comments (
    id           SERIAL  PRIMARY KEY,
    artifact_id  TEXT    NOT NULL REFERENCES project_artifacts(id) ON DELETE CASCADE,
    author       TEXT    NOT NULL,
    content      TEXT    NOT NULL,
    resolved     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at   FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS jira_stories (
    id              TEXT    PRIMARY KEY,
    project_id      TEXT    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    jira_key        TEXT    NOT NULL DEFAULT '',
    epic_id         TEXT    NOT NULL DEFAULT '',
    title           TEXT    NOT NULL,
    description     TEXT    NOT NULL DEFAULT '',
    acceptance_criteria TEXT NOT NULL DEFAULT '',
    story_points    INT     NOT NULL DEFAULT 0,
    quality_score   FLOAT   NOT NULL DEFAULT 0.0,
    status          TEXT    NOT NULL DEFAULT 'draft',
    labels          JSONB   NOT NULL DEFAULT '[]',
    brd_reference   TEXT    NOT NULL DEFAULT '',
    created_at      FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS framework_inventory (
    id             SERIAL  PRIMARY KEY,
    project_id     TEXT    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    framework_name TEXT    NOT NULL,
    current_version TEXT   NOT NULL,
    latest_version  TEXT   NOT NULL DEFAULT '',
    eol_date        TEXT   NOT NULL DEFAULT '',
    risk_level      TEXT   NOT NULL DEFAULT 'unknown',
    last_scanned    FLOAT  NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS cve_findings (
    id             TEXT    PRIMARY KEY,
    project_id     TEXT    NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    cve_id         TEXT    NOT NULL,
    severity       TEXT    NOT NULL DEFAULT 'unknown',
    package_name   TEXT    NOT NULL,
    affected_version TEXT  NOT NULL,
    fixed_version   TEXT   NOT NULL DEFAULT '',
    cvss_score      FLOAT  NOT NULL DEFAULT 0.0,
    status          TEXT   NOT NULL DEFAULT 'open',
    jira_ticket     TEXT   NOT NULL DEFAULT '',
    created_at      FLOAT  NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at      FLOAT  NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE TABLE IF NOT EXISTS pr_reviews (
    id                TEXT    PRIMARY KEY,
    project_id        TEXT    REFERENCES projects(id),
    pr_url            TEXT    NOT NULL,
    pr_number         INT     NOT NULL DEFAULT 0,
    repo              TEXT    NOT NULL DEFAULT '',
    score_total       FLOAT   NOT NULL DEFAULT 0.0,
    score_correctness FLOAT   NOT NULL DEFAULT 0.0,
    score_coverage    FLOAT   NOT NULL DEFAULT 0.0,
    score_architecture FLOAT  NOT NULL DEFAULT 0.0,
    score_security    FLOAT   NOT NULL DEFAULT 0.0,
    score_docs        FLOAT   NOT NULL DEFAULT 0.0,
    decision          TEXT    NOT NULL DEFAULT 'pending',
    review_comment    TEXT    NOT NULL DEFAULT '',
    threshold         FLOAT   NOT NULL DEFAULT 7.0,
    auto_blocked      BOOLEAN NOT NULL DEFAULT FALSE,
    created_at        FLOAT   NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

CREATE INDEX IF NOT EXISTS idx_projects_status    ON projects (status);
CREATE INDEX IF NOT EXISTS idx_projects_stage     ON projects (current_stage);
CREATE INDEX IF NOT EXISTS idx_stages_project     ON project_stages (project_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_project  ON project_artifacts (project_id);
CREATE INDEX IF NOT EXISTS idx_artifacts_stage    ON project_artifacts (stage_id);
CREATE INDEX IF NOT EXISTS idx_stories_project    ON jira_stories (project_id);
CREATE INDEX IF NOT EXISTS idx_cve_project        ON cve_findings (project_id);
CREATE INDEX IF NOT EXISTS idx_cve_severity       ON cve_findings (severity);
CREATE INDEX IF NOT EXISTS idx_pr_reviews_project ON pr_reviews (project_id);
"""


# ─────────────────────────────────────────────────────────────────────────────
# PostgresClient
# ─────────────────────────────────────────────────────────────────────────────

class PostgresClient:
    """
    Async Postgres client backed by asyncpg connection pool.
    All methods are safe to call even when Postgres is unavailable —
    they silently return None / [] instead of raising.
    """

    def __init__(self, dsn: str):
        self._dsn = dsn
        self._pool = None          # asyncpg.Pool | None

    # ── Lifecycle ─────────────────────────────────────────────

    async def connect(self):
        """Open connection pool and ensure schema exists."""
        try:
            import asyncpg
            self._pool = await asyncpg.create_pool(
                self._dsn,
                min_size=2,
                max_size=10,
                command_timeout=15,
                server_settings={"application_name": "agentOS"},
            )
            await self._ensure_schema()
            print("  [DB] Connected to Postgres ✓")
        except Exception as exc:
            print(f"  [DB] Postgres unavailable ({exc.__class__.__name__}) — running without durable storage")
            self._pool = None

    async def disconnect(self):
        if self._pool:
            await self._pool.close()
            print("  [DB] Postgres pool closed")

    async def _ensure_schema(self):
        async with self._pool.acquire() as conn:
            await conn.execute(_SCHEMA_SQL)

    @property
    def available(self) -> bool:
        return self._pool is not None

    # ── Sessions ──────────────────────────────────────────────

    async def get_session(self, session_id: str) -> dict | None:
        """Load a session from Postgres. Returns None if not found or DB unavailable."""
        if not self._pool:
            return None
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    "SELECT session_id, history, variables, run_ids FROM sessions WHERE session_id = $1",
                    session_id,
                )
            if not row:
                return None
            return {
                "session_id": row["session_id"],
                "history":   _json_col(row["history"]),
                "variables": _json_col(row["variables"]),
                "run_ids":   _json_col(row["run_ids"]),
            }
        except Exception as exc:
            print(f"  [DB] get_session error: {exc}")
            return None

    async def upsert_session(self, session_id: str, history: list, variables: dict, run_ids: list | None = None):
        """Insert or update a session. Safe no-op if DB unavailable."""
        if not self._pool:
            return
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO sessions (session_id, history, variables, run_ids, updated_at)
                    VALUES ($1, $2::jsonb, $3::jsonb, $4::jsonb, $5)
                    ON CONFLICT (session_id) DO UPDATE
                        SET history    = $2::jsonb,
                            variables  = $3::jsonb,
                            run_ids    = $4::jsonb,
                            updated_at = $5
                    """,
                    session_id,
                    json.dumps(history),
                    json.dumps(variables, default=str),
                    json.dumps(run_ids or []),
                    time.time(),
                )
        except Exception as exc:
            print(f"  [DB] upsert_session error: {exc}")

    async def list_sessions(self, limit: int = 50) -> list[dict]:
        if not self._pool:
            return []
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT session_id, updated_at FROM sessions ORDER BY updated_at DESC LIMIT $1",
                    limit,
                )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ── Tasks ─────────────────────────────────────────────────

    async def insert_task(self, task: dict) -> int | None:
        """Persist a new task; returns the DB-assigned id."""
        if not self._pool:
            return None
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow(
                    """
                    INSERT INTO tasks (goal, agent_type, schedule, status, user_id, created_at)
                    VALUES ($1, $2, $3, $4, $5, $6)
                    RETURNING id
                    """,
                    task.get("goal", ""),
                    task.get("agent_type", "auto"),
                    task.get("schedule", "now"),
                    task.get("status", "running"),
                    task.get("user_id", "system"),
                    task.get("created_at", ""),
                )
            return row["id"] if row else None
        except Exception as exc:
            print(f"  [DB] insert_task error: {exc}")
            return None

    async def update_task(
        self,
        task_id: int,
        *,
        status: str,
        result: str | None = None,
        session_id: str | None = None,
        agent_type: str | None = None,
    ):
        """Update task status, result and optional metadata."""
        if not self._pool:
            return
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    """
                    UPDATE tasks
                    SET    status     = $2,
                           result     = COALESCE($3, result),
                           session_id = COALESCE($4, session_id),
                           agent_type = COALESCE($5, agent_type),
                           updated_at = $6
                    WHERE  id = $1
                    """,
                    task_id, status, result, session_id, agent_type, time.time(),
                )
        except Exception as exc:
            print(f"  [DB] update_task error: {exc}")

    async def list_tasks(self, limit: int = 200) -> list[dict]:
        """Load recent tasks ordered newest-first."""
        if not self._pool:
            return []
        try:
            async with self._pool.acquire() as conn:
                rows = await conn.fetch(
                    "SELECT * FROM tasks ORDER BY id DESC LIMIT $1", limit
                )
            return [dict(r) for r in rows]
        except Exception:
            return []

    async def get_task(self, task_id: int) -> dict | None:
        if not self._pool:
            return None
        try:
            async with self._pool.acquire() as conn:
                row = await conn.fetchrow("SELECT * FROM tasks WHERE id = $1", task_id)
            return dict(row) if row else None
        except Exception:
            return None

    async def delete_task(self, task_id: int):
        """Hard-delete a task from Postgres."""
        if not self._pool:
            return
        try:
            async with self._pool.acquire() as conn:
                await conn.execute("DELETE FROM tasks WHERE id = $1", task_id)
        except Exception as exc:
            print(f"  [DB] delete_task error: {exc}")

    # ── Agent Runs (audit trail) ──────────────────────────────

    async def insert_run(self, run: dict):
        """
        Insert an immutable agent-run audit record.
        Silently ignores duplicates (run_id is the PK).
        """
        if not self._pool:
            return
        try:
            async with self._pool.acquire() as conn:
                await conn.execute(
                    """
                    INSERT INTO agent_runs
                        (run_id, session_id, agent_type, goal, result,
                         steps, eval_score, cost_usd, latency_ms, success)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                    ON CONFLICT (run_id) DO NOTHING
                    """,
                    run.get("run_id", ""),
                    run.get("session_id"),
                    run.get("agent_type"),
                    run.get("goal", ""),
                    str(run.get("result", "")),
                    int(run.get("steps", 0)),
                    float(run["eval_score"]) if run.get("eval_score") is not None else None,
                    float(run.get("cost_usd", 0.0)),
                    float(run.get("latency_ms", 0.0)) if run.get("latency_ms") else None,
                    bool(run.get("success", True)),
                )
        except Exception as exc:
            print(f"  [DB] insert_run error: {exc}")

    async def list_runs(self, session_id: str | None = None, limit: int = 50) -> list[dict]:
        if not self._pool:
            return []
        try:
            async with self._pool.acquire() as conn:
                if session_id:
                    rows = await conn.fetch(
                        "SELECT * FROM agent_runs WHERE session_id=$1 ORDER BY created_at DESC LIMIT $2",
                        session_id, limit,
                    )
                else:
                    rows = await conn.fetch(
                        "SELECT * FROM agent_runs ORDER BY created_at DESC LIMIT $1", limit
                    )
            return [dict(r) for r in rows]
        except Exception:
            return []


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _json_col(value) -> Any:
    """asyncpg returns JSONB columns as already-parsed Python objects."""
    if isinstance(value, str):
        return json.loads(value)
    return value or {}


# ── Skill Catalog methods (added to PostgresClient via monkey-patch pattern) ──
# We extend the class directly here to keep the file organised.

async def _upsert_skill_catalog(self, record: dict):
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO skill_catalog
                    (name, description, category, source_type, icon, version,
                     status, connector_id, tags, parameters, implementation,
                     install_count, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9::jsonb,$10::jsonb,$11::jsonb,$12,$13)
                ON CONFLICT (name) DO UPDATE SET
                    description    = $2,
                    category       = $3,
                    source_type    = $4,
                    icon           = $5,
                    version        = $6,
                    status         = $7,
                    connector_id   = $8,
                    tags           = $9::jsonb,
                    parameters     = $10::jsonb,
                    implementation = $11::jsonb,
                    install_count  = $12,
                    updated_at     = $13
                """,
                record["name"], record["description"], record.get("category", "custom"),
                record.get("source_type", "python"), record.get("icon", "⚙️"),
                record.get("version", "1.0.0"), record.get("status", "active"),
                record.get("connector_id"),
                json.dumps(record.get("tags", [])),
                json.dumps(record.get("parameters", [])),
                json.dumps(record.get("implementation", {})),
                record.get("install_count", 0),
                time.time(),
            )
    except Exception as exc:
        print(f"  [DB] upsert_skill_catalog error: {exc}")

async def _list_skill_catalog(self) -> list[dict]:
    if not self._pool:
        return []
    try:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM skill_catalog ORDER BY updated_at DESC")
        return [dict(r) for r in rows]
    except Exception:
        return []

async def _delete_skill_catalog(self, name: str):
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM skill_catalog WHERE name = $1", name)
    except Exception as exc:
        print(f"  [DB] delete_skill_catalog error: {exc}")

async def _upsert_connector(self, cfg):
    if not self._pool:
        return
    try:
        from dataclasses import asdict
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO connectors
                    (id, name, type, base_url, auth_type, credentials_enc,
                     headers, timeout_s, status, error_msg, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10,$11)
                ON CONFLICT (id) DO UPDATE SET
                    name            = $2,
                    type            = $3,
                    base_url        = $4,
                    auth_type       = $5,
                    credentials_enc = $6,
                    headers         = $7::jsonb,
                    timeout_s       = $8,
                    status          = $9,
                    error_msg       = $10,
                    updated_at      = $11
                """,
                cfg.id, cfg.name, cfg.type, cfg.base_url, cfg.auth_type,
                cfg.credentials_enc, json.dumps(cfg.headers),
                cfg.timeout_s, cfg.status, cfg.error_msg, time.time(),
            )
    except Exception as exc:
        print(f"  [DB] upsert_connector error: {exc}")

async def _list_connectors(self) -> list[dict]:
    if not self._pool:
        return []
    try:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM connectors ORDER BY updated_at DESC")
        return [dict(r) for r in rows]
    except Exception:
        return []

async def _delete_connector(self, connector_id: str):
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM connectors WHERE id = $1", connector_id)
    except Exception as exc:
        print(f"  [DB] delete_connector error: {exc}")

# ── Agent methods ─────────────────────────────────────────────────────────────────────────────

async def _upsert_agent(self, a: dict):
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO agents
                    (id, name, archetype, icon, description, system_prompt,
                     allowed_skills, max_iterations, max_cost_usd, tags,
                     is_active, pipeline_steps, event_triggers, created_by, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8,$9,$10::jsonb,$11,$12::jsonb,$13::jsonb,$14,$15)
                ON CONFLICT (id) DO UPDATE SET
                    name           = $2,
                    archetype      = $3,
                    icon           = $4,
                    description    = $5,
                    system_prompt  = $6,
                    allowed_skills = $7::jsonb,
                    max_iterations = $8,
                    max_cost_usd   = $9,
                    tags           = $10::jsonb,
                    is_active      = $11,
                    pipeline_steps = $12::jsonb,
                    event_triggers = $13::jsonb,
                    created_by     = $14,
                    updated_at     = $15
                """,
                a["id"], a["name"], a["archetype"], a["icon"], a["description"],
                a["system_prompt"],
                json.dumps(a.get("allowed_skills", [])),
                int(a.get("max_iterations", 10)),
                float(a.get("max_cost_usd", 0.50)),
                json.dumps(a.get("tags", [])),
                bool(a.get("is_active", True)),
                json.dumps(a.get("pipeline_steps", [])),
                json.dumps(a.get("event_triggers", [])),
                a.get("created_by", "system"),
                time.time(),
            )
    except Exception as exc:
        print(f"  [DB] upsert_agent error: {exc}")

async def _list_agents(self) -> list[dict]:
    if not self._pool:
        return []
    try:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch("SELECT * FROM agents ORDER BY updated_at DESC")
        return [dict(r) for r in rows]
    except Exception:
        return []

async def _list_agent_runs(self, agent_id: str, limit: int = 20) -> list[dict]:
    if not self._pool:
        return []
    try:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM agent_runs WHERE agent_type = $1 OR run_id LIKE $2 ORDER BY created_at DESC LIMIT $3",
                agent_id, f"{agent_id}%", limit,
            )
        return [dict(r) for r in rows]
    except Exception:
        return []

# Bind methods to PostgresClient
PostgresClient.upsert_skill_catalog = _upsert_skill_catalog
PostgresClient.list_skill_catalog   = _list_skill_catalog
PostgresClient.delete_skill_catalog = _delete_skill_catalog
PostgresClient.upsert_connector     = _upsert_connector
PostgresClient.list_connectors      = _list_connectors
PostgresClient.delete_connector     = _delete_connector
PostgresClient.upsert_agent         = _upsert_agent
PostgresClient.list_agents          = _list_agents
PostgresClient.list_agent_runs      = _list_agent_runs


# ── Skill Groups ──────────────────────────────────────────────────────────────

async def _upsert_skill_group(self, group: dict):
    """Persist a SkillGroup (user-defined only; Python groups need no DB storage)."""
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO skill_groups
                    (id, label, icon, description, category, connector_type,
                     members, tags, source, version, updated_at)
                VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb,$8::jsonb,$9,$10,$11)
                ON CONFLICT (id) DO UPDATE SET
                    label          = $2,
                    icon           = $3,
                    description    = $4,
                    category       = $5,
                    connector_type = $6,
                    members        = $7::jsonb,
                    tags           = $8::jsonb,
                    source         = $9,
                    version        = $10,
                    updated_at     = $11
                """,
                group["id"], group["label"], group.get("icon", "⚙️"),
                group.get("description", ""), group.get("category", "custom"),
                group.get("connector_type", ""),
                json.dumps(group.get("members", [])),
                json.dumps(group.get("tags", [])),
                group.get("source", "user-defined"),
                group.get("version", "1.0.0"),
                time.time(),
            )
    except Exception as exc:
        print(f"  [DB] upsert_skill_group error: {exc}")


async def _list_skill_groups(self) -> list[dict]:
    """Load only user-defined groups (source='user-defined'). Python groups reload at import."""
    if not self._pool:
        return []
    try:
        async with self._pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT * FROM skill_groups WHERE source = 'user-defined' ORDER BY updated_at DESC"
            )
        result = []
        for r in rows:
            d = dict(r)
            d["members"] = json.loads(d["members"]) if isinstance(d["members"], str) else (d["members"] or [])
            d["tags"]    = json.loads(d["tags"])    if isinstance(d["tags"], str)    else (d["tags"] or [])
            result.append(d)
        return result
    except Exception:
        return []


async def _delete_skill_group(self, group_id: str):
    if not self._pool:
        return
    try:
        async with self._pool.acquire() as conn:
            await conn.execute("DELETE FROM skill_groups WHERE id = $1", group_id)
    except Exception as exc:
        print(f"  [DB] delete_skill_group error: {exc}")


PostgresClient.upsert_skill_group = _upsert_skill_group
PostgresClient.list_skill_groups  = _list_skill_groups
PostgresClient.delete_skill_group = _delete_skill_group


# ── Singleton ──────────────────────────────────────────────
db = PostgresClient(dsn=settings.postgres_url)
