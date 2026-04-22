-- docker/postgres/init.sql
-- Runs automatically the FIRST time the Postgres container starts.
-- Creates all tables needed by AgentOS (db.py applies the same DDL at runtime,
-- so this script is purely a convenience bootstrap for fresh environments).

-- ─────────────────────────────────────────────────────────────────────────────
-- Sessions — conversation context & variable store
-- ─────────────────────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT        PRIMARY KEY,
    history     JSONB       NOT NULL DEFAULT '[]',
    variables   JSONB       NOT NULL DEFAULT '{}',
    run_ids     JSONB       NOT NULL DEFAULT '[]',
    created_at  FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW()),
    updated_at  FLOAT       NOT NULL DEFAULT EXTRACT(EPOCH FROM NOW())
);

-- ─────────────────────────────────────────────────────────────────────────────
-- Tasks — background job records with full lifecycle
-- ─────────────────────────────────────────────────────────────────────────────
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

-- ─────────────────────────────────────────────────────────────────────────────
-- Agent Runs — immutable audit trail for every agent execution
-- ─────────────────────────────────────────────────────────────────────────────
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

-- ─────────────────────────────────────────────────────────────────────────────
-- Indexes
-- ─────────────────────────────────────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_tasks_status     ON tasks (status);
CREATE INDEX IF NOT EXISTS idx_tasks_user       ON tasks (user_id);
CREATE INDEX IF NOT EXISTS idx_tasks_updated    ON tasks (updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_session     ON agent_runs (session_id);
CREATE INDEX IF NOT EXISTS idx_runs_created     ON agent_runs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions (updated_at DESC);
