"""
layer6_infrastructure/cache.py

Redis hot-cache with async interface and graceful degradation.

Key namespaces:
  session:<id>   → JSONB dict   { history, variables, run_ids }
  task:<id>      → JSONB dict   task record snapshot (24 h TTL)

Falls back to in-memory dict when Redis is unavailable (dev mode).
"""
from __future__ import annotations
import json
import hashlib
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


class CacheClient:
    """
    Redis-backed hot cache.
    Falls back to in-memory dict when Redis is not available (dev/test mode).
    """

    SESSION_TTL = 86_400      # 24 h
    TASK_TTL    = 604_800     # 7 days

    def __init__(self, redis_url: str = "redis://localhost:6379"):
        self._memory: dict[str, str] = {}   # in-memory fallback
        self._redis = None
        self._redis_url = redis_url

    # ── Lifecycle ──────────────────────────────────────────

    async def connect(self):
        try:
            import redis.asyncio as aioredis
            self._redis = await aioredis.from_url(
                self._redis_url, decode_responses=True, socket_connect_timeout=3
            )
            await self._redis.ping()
            print("  [Cache] Connected to Redis ✓")
        except Exception as exc:
            print(f"  [Cache] Redis unavailable ({exc.__class__.__name__}) — using in-memory fallback")
            self._redis = None

    async def disconnect(self):
        if self._redis:
            await self._redis.aclose()

    @property
    def available(self) -> bool:
        return self._redis is not None

    # ── Primitives ───────────────────────────────────────────

    async def get(self, key: str) -> Any | None:
        raw = (await self._redis.get(key)) if self._redis else self._memory.get(key)
        return json.loads(raw) if raw else None

    async def set(self, key: str, value: Any, ttl_seconds: int = SESSION_TTL):
        serialised = json.dumps(value, default=str)
        if self._redis:
            await self._redis.set(key, serialised, ex=ttl_seconds)
        else:
            self._memory[key] = serialised

    async def delete(self, key: str):
        if self._redis:
            await self._redis.delete(key)
        else:
            self._memory.pop(key, None)

    async def exists(self, key: str) -> bool:
        if self._redis:
            return bool(await self._redis.exists(key))
        return key in self._memory

    # ── Session helpers ────────────────────────────────────────

    def _skey(self, session_id: str) -> str:
        return f"session:{session_id}"

    async def get_session(self, session_id: str) -> dict | None:
        """Load full session dict from Redis."""
        return await self.get(self._skey(session_id))

    async def set_session(self, session_id: str, session: dict):
        """Persist full session dict to Redis (24 h TTL)."""
        await self.set(self._skey(session_id), session, ttl_seconds=self.SESSION_TTL)

    async def append_history(self, session_id: str, role: str, content: str):
        """Append one message to the session's history list."""
        key = self._skey(session_id)
        session = await self.get(key) or {
            "session_id": session_id, "history": [], "variables": {}, "run_ids": []
        }
        session["history"].append({"role": role, "content": content})
        await self.set(key, session, ttl_seconds=self.SESSION_TTL)

    async def set_variable(self, session_id: str, var_key: str, value: Any):
        """Set a named variable on a session."""
        key = self._skey(session_id)
        session = await self.get(key) or {
            "session_id": session_id, "history": [], "variables": {}, "run_ids": []
        }
        session["variables"][var_key] = value
        await self.set(key, session, ttl_seconds=self.SESSION_TTL)

    # ── Utility ──────────────────────────────────────────────

    @staticmethod
    def make_key(*parts: str) -> str:
        raw = ":".join(parts)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


cache = CacheClient(redis_url=settings.redis_url)
