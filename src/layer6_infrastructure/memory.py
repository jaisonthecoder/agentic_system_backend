"""
layer6_infrastructure/memory.py

Semantic per-user memory powered by mem0ai (Phase 7).

Stores and retrieves developer preferences, past decisions, and negative
feedback so the platform remembers context across sessions.

Integration points:
  - orchestrator.run() → inject_memories() before agent starts
  - orchestrator.run() → store_memory() after agent completes
  - POST /api/v1/feedback → store negative feedback (score ≤ 2) as memory

Graceful fallback: if mem0ai is not installed, all methods are no-ops.
No errors thrown — the platform just runs without memory.

Setup:
  pip install mem0ai
  Set POSTGRES_URL in .env (pgvector must be enabled: CREATE EXTENSION vector)
"""
from __future__ import annotations
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

_MEM0_AVAILABLE = False
_mem0_client = None


def _init_client():
    global _mem0_client, _MEM0_AVAILABLE
    if _mem0_client is not None:
        return _mem0_client
    try:
        from mem0 import Memory
        from config.settings import settings

        config = {
            "vector_store": {
                "provider": "pgvector",
                "config": {
                    "connection_string": settings.postgres_url,
                    "collection_name": "agent_memories",
                    "embedding_model_dims": 1536,
                },
            },
            "llm": {
                "provider": "litellm",
                "config": {
                    "model": "gpt-4o-mini",   # mem0 uses this for synthesis
                },
            },
        }
        _mem0_client = Memory.from_config(config)
        _MEM0_AVAILABLE = True
        print("  [Memory] mem0ai semantic memory initialized with pgvector")
        return _mem0_client
    except ImportError:
        print("  [Memory] mem0ai not installed — semantic memory disabled")
        return None
    except Exception as e:
        print(f"  [Memory] mem0ai init failed ({e}) — memory disabled")
        return None


class SemanticMemoryManager:
    """
    Manages per-user semantic memory using mem0ai.

    Each developer (user_id) gets their own memory namespace.
    Memories are stored as natural language sentences and retrieved by
    semantic similarity to the current goal.

    Example memories stored:
      - "User prefers TypeScript over JavaScript"
      - "User rejected verbose error messages in PR reviews"
      - "User's default Jira project is PROJ-42"
    """

    def is_available(self) -> bool:
        return _MEM0_AVAILABLE or self._check_lazy()

    def _check_lazy(self) -> bool:
        client = _init_client()
        return client is not None

    async def inject_memories(
        self,
        goal: str,
        user_id: str,
        limit: int = 5,
    ) -> str:
        """
        Retrieve the most relevant memories for the current goal.
        Returns a formatted string to inject into the agent's system prompt.

        Called by orchestrator.run() before agent execution starts.
        """
        client = _init_client()
        if client is None:
            return ""
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            results = await loop.run_in_executor(
                None,
                lambda: client.search(query=goal, user_id=user_id, limit=limit),
            )
            if not results:
                return ""
            memory_lines = []
            for r in results:
                memory_text = r.get("memory", "") if isinstance(r, dict) else str(r)
                if memory_text:
                    memory_lines.append(f"- {memory_text}")
            if not memory_lines:
                return ""
            context = "User memory (preferences and past decisions):\n" + "\n".join(memory_lines)
            print(f"  [Memory] Injected {len(memory_lines)} memories for user={user_id}")
            return context
        except Exception as e:
            print(f"  [Memory] inject failed: {e}")
            return ""

    async def store_memory(
        self,
        content: str,
        user_id: str,
        metadata: dict | None = None,
    ):
        """
        Store a new memory for a user after an agent run.
        Called by orchestrator.run() after completion.

        content: the decision, preference, or outcome to remember
        """
        client = _init_client()
        if client is None:
            return
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                None,
                lambda: client.add(
                    messages=[{"role": "user", "content": content}],
                    user_id=user_id,
                    metadata=metadata or {},
                ),
            )
        except Exception as e:
            print(f"  [Memory] store failed: {e}")

    async def store_negative_feedback(
        self,
        session_id: str,
        goal: str,
        result: str,
        user_id: str,
        score: int,
        comment: str = "",
    ):
        """
        Store negative feedback (score ≤ 2) as a memory so the agent
        avoids the same behaviour in future runs.

        Called from POST /api/v1/feedback when score <= 2.
        """
        if score > 2:
            return
        content = (
            f"User rated this response {score}/5 (bad). "
            f"Goal was: '{goal[:100]}'. "
            f"The agent response was unsatisfactory. "
            + (f"User comment: {comment}" if comment else "Avoid similar responses.")
        )
        await self.store_memory(content, user_id=user_id, metadata={
            "type": "negative_feedback",
            "session_id": session_id,
            "score": score,
        })
        print(f"  [Memory] Stored negative feedback for user={user_id} score={score}")

    async def get_all_memories(self, user_id: str) -> list[dict]:
        """Return all stored memories for a user (for debugging/admin)."""
        client = _init_client()
        if client is None:
            return []
        try:
            import asyncio
            loop = asyncio.get_event_loop()
            results = await loop.run_in_executor(
                None,
                lambda: client.get_all(user_id=user_id),
            )
            return results if isinstance(results, list) else []
        except Exception as e:
            return [{"error": str(e)}]


# ─────────────────────────────────────────────────────────────────────────────
# Singleton
# ─────────────────────────────────────────────────────────────────────────────

memory_manager = SemanticMemoryManager()
