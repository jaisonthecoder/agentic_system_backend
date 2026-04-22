"""
layer6_infrastructure/cache.py
Redis hot-cache with async interface and graceful degradation.
"""
from __future__ import annotations
import json
import hashlib
from typing import Any


class CacheClient:
    """
    Redis-backed hot cache.
    Falls back to in-memory dict when Redis is not available (dev/test mode).
    """

    def __init__(self, redis_url: str = "redis://localhost:6379"):
        self._memory: dict[str, str] = {}   # fallback
        self._redis = None
        self._redis_url = redis_url

    async def connect(self):
        try:
            import redis.asyncio as aioredis
            self._redis = await aioredis.from_url(self._redis_url, decode_responses=True)
            await self._redis.ping()
            print("  [Cache] Connected to Redis ✓")
        except Exception:
            print("  [Cache] Redis unavailable — using in-memory fallback")
            self._redis = None

    async def get(self, key: str) -> Any | None:
        raw = None
        if self._redis:
            raw = await self._redis.get(key)
        else:
            raw = self._memory.get(key)
        return json.loads(raw) if raw else None

    async def set(self, key: str, value: Any, ttl_seconds: int = 300):
        serialised = json.dumps(value)
        if self._redis:
            await self._redis.set(key, serialised, ex=ttl_seconds)
        else:
            self._memory[key] = serialised

    async def delete(self, key: str):
        if self._redis:
            await self._redis.delete(key)
        else:
            self._memory.pop(key, None)

    @staticmethod
    def make_key(*parts: str) -> str:
        raw = ":".join(parts)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]


cache = CacheClient()
