"""
layer6_infrastructure/artifact_store.py

Versioned artifact storage for the AI Portal project pipeline.

Every stage of every project produces artifacts (structured intent,
architecture proposals, agent outputs, QA plans, etc.).  Every artifact is
versioned so the team can recall any historical state instantly.

Architecture
────────────
  Hot path  — Redis (sub-millisecond, keyed by project+stage+version)
  Cold path — Postgres JSONB (permanent, queryable)
  Optional  — local filesystem / Azure Blob for large binary artifacts

Usage
─────
  from src.layer6_infrastructure.artifact_store import artifact_store

  aid = await artifact_store.save(
      project_id="proj-abc",
      stage="intent_extraction",
      artifact_type="structured_intent",
      content={"bounded_contexts": [...]},
      content_text="Raw extracted text…",
      created_by="user-1",
  )

  art = await artifact_store.get(project_id="proj-abc", stage="intent_extraction")
  versions = await artifact_store.list_versions("proj-abc", "intent_extraction")
"""
from __future__ import annotations
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer6_infrastructure.cache import cache
from src.layer6_infrastructure.db import db


# ─────────────────────────────────────────────────────────────────────────────
# Data model
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Artifact:
    id: str
    project_id: str
    stage_name: str
    artifact_type: str
    content: dict
    content_text: str
    version: int
    content_hash: str
    filename: str
    created_by: str
    created_at: float
    stage_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "project_id": self.project_id,
            "stage_name": self.stage_name,
            "artifact_type": self.artifact_type,
            "content": self.content,
            "content_text": self.content_text,
            "version": self.version,
            "content_hash": self.content_hash,
            "filename": self.filename,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "stage_id": self.stage_id,
        }


# ─────────────────────────────────────────────────────────────────────────────
# ArtifactStore
# ─────────────────────────────────────────────────────────────────────────────

class ArtifactStore:
    """Hot-cold dual store for project artifacts."""

    _TTL = 86_400 * 7   # Redis TTL: 7 days

    # ── Cache key helpers ─────────────────────────────────────────────────────

    def _hot_key(self, project_id: str, stage: str, version: int | str = "latest") -> str:
        return f"artifact:{project_id}:{stage}:{version}"

    # ── Save ──────────────────────────────────────────────────────────────────

    async def save(
        self,
        project_id: str,
        stage: str,
        artifact_type: str,
        content: dict,
        content_text: str = "",
        filename: str = "",
        created_by: str = "system",
        stage_id: int | None = None,
    ) -> str:
        """Persist an artifact; returns the new artifact ID."""
        artifact_id = uuid.uuid4().hex
        content_hash = hashlib.sha256(
            json.dumps(content, sort_keys=True).encode()
        ).hexdigest()[:16]

        # Determine next version number
        existing = await self.list_versions(project_id, stage)
        version = (max((a["version"] for a in existing), default=0)) + 1

        artifact = Artifact(
            id=artifact_id,
            project_id=project_id,
            stage_name=stage,
            artifact_type=artifact_type,
            content=content,
            content_text=content_text,
            version=version,
            content_hash=content_hash,
            filename=filename,
            created_by=created_by,
            created_at=time.time(),
            stage_id=stage_id,
        )

        # ── Persist to Postgres ──────────────────────────────────────────────
        if db.available:
            try:
                await db._pool.execute(
                    """
                    INSERT INTO project_artifacts
                        (id, project_id, stage_id, artifact_type, filename,
                         content, content_text, version, content_hash, created_by, created_at)
                    VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                    """,
                    artifact_id,
                    project_id,
                    stage_id,
                    artifact_type,
                    filename,
                    json.dumps(content),
                    content_text,
                    version,
                    content_hash,
                    created_by,
                    artifact.created_at,
                )
            except Exception as e:
                print(f"  [ArtifactStore] Postgres save error: {e}")

        # ── Cache hot path ───────────────────────────────────────────────────
        payload = json.dumps(artifact.to_dict())
        if cache.available:
            try:
                r = cache._redis
                await r.set(self._hot_key(project_id, stage, version), payload, ex=self._TTL)
                await r.set(self._hot_key(project_id, stage, "latest"), payload, ex=self._TTL)
            except Exception:
                pass

        return artifact_id

    # ── Get (latest or specific version) ─────────────────────────────────────

    async def get(
        self,
        project_id: str,
        stage: str,
        version: int | str = "latest",
    ) -> Artifact | None:
        # Try Redis first
        if cache.available:
            try:
                raw = await cache._redis.get(self._hot_key(project_id, stage, version))
                if raw:
                    d = json.loads(raw)
                    return Artifact(**{k: d[k] for k in Artifact.__dataclass_fields__})
            except Exception:
                pass

        # Fallback to Postgres
        if not db.available:
            return None
        try:
            if version == "latest":
                row = await db._pool.fetchrow(
                    """SELECT * FROM project_artifacts
                       WHERE project_id=$1
                         AND artifact_type NOT IN ('raw_text')
                       ORDER BY version DESC LIMIT 1""",
                    project_id,
                )
            else:
                row = await db._pool.fetchrow(
                    "SELECT * FROM project_artifacts WHERE project_id=$1 AND version=$2",
                    project_id, int(version),
                )
            if not row:
                return None
            d = dict(row)
            d["content"] = json.loads(d["content"]) if isinstance(d["content"], str) else (d["content"] or {})
            return Artifact(
                id=d["id"], project_id=d["project_id"], stage_name=stage,
                artifact_type=d["artifact_type"], content=d["content"],
                content_text=d.get("content_text", ""), version=d["version"],
                content_hash=d.get("content_hash", ""), filename=d.get("filename", ""),
                created_by=d.get("created_by", "system"), created_at=d["created_at"],
                stage_id=d.get("stage_id"),
            )
        except Exception as e:
            print(f"  [ArtifactStore] Postgres get error: {e}")
            return None

    # ── List versions ─────────────────────────────────────────────────────────

    async def list_versions(self, project_id: str, stage: str) -> list[dict]:
        if not db.available:
            return []
        try:
            rows = await db._pool.fetch(
                """SELECT id, version, artifact_type, content_hash, created_by, created_at
                   FROM project_artifacts
                   WHERE project_id=$1
                   ORDER BY version ASC""",
                project_id,
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ── List all artifacts for a project ─────────────────────────────────────

    async def list_for_project(self, project_id: str) -> list[dict]:
        if not db.available:
            return []
        try:
            rows = await db._pool.fetch(
                """SELECT id, project_id, stage_id, artifact_type, filename,
                          version, content_hash, created_by, created_at
                   FROM project_artifacts WHERE project_id=$1
                   ORDER BY created_at DESC""",
                project_id,
            )
            return [dict(r) for r in rows]
        except Exception:
            return []

    # ── Simple diff (key additions/removals/changes at top level) ─────────────

    def diff(self, content_a: dict, content_b: dict) -> dict:
        """Return a shallow diff of two artifact content dicts."""
        added = {k: content_b[k] for k in content_b if k not in content_a}
        removed = {k: content_a[k] for k in content_a if k not in content_b}
        changed = {
            k: {"before": content_a[k], "after": content_b[k]}
            for k in content_a
            if k in content_b and content_a[k] != content_b[k]
        }
        return {"added": added, "removed": removed, "changed": changed}


artifact_store = ArtifactStore()
