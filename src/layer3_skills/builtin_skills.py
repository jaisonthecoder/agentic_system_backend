"""
layer3_skills/builtin_skills.py

Built-in atomic skills: file I/O, web search (mock), code execution, summarisation.
Auto-registered via @skill decorator.
"""
from __future__ import annotations
import os
import json
import subprocess
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from src.layer3_skills.registry import skill
from config.settings import settings


# ── File I/O ──────────────────────────────────────────────────────────────────

@skill(name="read_file", description="Read the contents of a file from the filesystem")
async def read_file(path: str) -> str:
    try:
        with open(path, "r") as f:
            return f.read()
    except FileNotFoundError:
        return f"ERROR: File '{path}' not found"
    except Exception as e:
        return f"ERROR: {e}"


@skill(name="write_file", description="Write content to a file on the filesystem")
async def write_file(path: str, content: str) -> str:
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
        return f"Successfully wrote {len(content)} chars to '{path}'"
    except Exception as e:
        return f"ERROR: {e}"


# ── Web Search (Brave Search API with demo fallback) ─────────────────────────

@skill(name="web_search", description="Search the web for current information on any topic")
async def web_search(query: str) -> str:
    if settings.brave_api_key:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10, verify=False) as client:
                r = await client.get(
                    "https://api.search.brave.com/res/v1/web/search",
                    headers={
                        "Accept": "application/json",
                        "Accept-Encoding": "gzip",
                        "X-Subscription-Token": settings.brave_api_key,
                    },
                    params={"q": query, "count": 5, "text_decorations": False},
                )
                if r.status_code == 200:
                    data = r.json()
                    items = data.get("web", {}).get("results", [])
                    if items:
                        lines = [
                            f"\u2022 {item['title']}: {item.get('description', '').strip()}"
                            for item in items[:5]
                        ]
                        return f"Web search results for '{query}':\n" + "\n".join(lines)
        except Exception as e:
            print(f"  [web_search] Brave API error: {e} \u2014 using demo fallback")

    # Demo fallback (no API key or request failed)
    mock = {
        "python async": "Python asyncio provides async/await syntax for concurrent I/O.",
        "anthropic claude": "Claude is Anthropic's AI assistant, available via the Anthropic API.",
        "fastapi": "FastAPI is a modern Python web framework for building APIs with automatic docs.",
        "redis": "Redis is an in-memory data store used for caching and pub/sub messaging.",
        "postgres": "PostgreSQL is a powerful open-source relational database system.",
    }
    for key, val in mock.items():
        if key in query.lower():
            return f"[Demo] {val}"
    return f"[Demo] Search results for '{query}': No live results. Set BRAVE_API_KEY in .env for real search."


# ── Code Execution ─────────────────────────────────────────────────────────────

@skill(name="execute_python", description="Execute a Python code snippet and return the output")
async def execute_python(code: str) -> str:
    """Runs code using the current interpreter — works on Windows, Linux, and Mac."""
    try:
        result = subprocess.run(
            [sys.executable, "-c", code],   # sys.executable avoids python3 vs python issues
            capture_output=True, text=True, timeout=10,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        output = result.stdout or result.stderr or "(no output)"
        return output[:2000]   # cap output length
    except subprocess.TimeoutExpired:
        return "ERROR: Execution timed out (10s limit)"
    except Exception as e:
        return f"ERROR: {e}"


# ── Summarisation ─────────────────────────────────────────────────────────────

@skill(name="summarise_text", description="Summarise a long piece of text into concise bullet points")
async def summarise_text(text: str, max_points: int = 5) -> str:
    """Uses LLM for intelligent summarisation; extractive fallback if LLM unavailable."""
    try:
        # Lazy import avoids any circular dependency at module load time
        from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
        llm = get_llm_provider()
        prompt = (
            f"Summarise the following text into exactly {max_points} concise bullet points. "
            f"Start each bullet with '\u2022'. Be brief and informative.\n\n{text[:4000]}"
        )
        response = await llm.complete(messages=[LLMMessage(role="user", content=prompt)])
        if response.content and response.content.strip():
            return response.content.strip()
    except Exception:
        pass
    # Extractive fallback
    sentences = [s.strip() for s in text.replace("\n", " ").split(".") if len(s.strip()) > 20]
    selected = sentences[:max_points]
    return f"Summary ({len(selected)} points):\n" + "\n".join(f"\u2022 {s}." for s in selected)


# ─────────────────────────────────────────────────────────────────────────────
# Skill Group — auto-registers when this module is imported
# ─────────────────────────────────────────────────────────────────────────────

from src.layer3_skills.registry import skill_group_registry, SkillGroup  # noqa

skill_group_registry.register(SkillGroup(
    id="core-builtins",
    label="Core Built-ins",
    icon="⚡",
    description="Fundamental tools available to every agent: file I/O, web search, code execution, and text summarisation.",
    category="builtin",
    connector_type="",
    members=["read_file", "write_file", "web_search", "execute_python", "summarise_text"],
    tags=["builtin", "core", "file", "search", "code"],
    source="python",
))
