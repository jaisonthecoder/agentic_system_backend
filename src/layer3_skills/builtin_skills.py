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


# ── Web Search (mock — replace with real Brave/Serper API) ────────────────────

@skill(name="web_search", description="Search the web for current information")
async def web_search(query: str) -> str:
    # In production: call Brave Search, Serper, or Tavily API
    mock_results = {
        "python async": "Python asyncio provides async/await syntax for concurrent programming.",
        "anthropic claude": "Claude is Anthropic's AI assistant, available via API.",
        "default": f"Search results for '{query}': [Mock] Top result: relevant documentation found.",
    }
    for key, result in mock_results.items():
        if key in query.lower():
            return result
    return mock_results["default"]


# ── Code Execution ─────────────────────────────────────────────────────────────

@skill(name="execute_python", description="Execute a Python code snippet and return the output")
async def execute_python(code: str) -> str:
    """Sandboxed Python execution (subprocess with timeout)."""
    try:
        result = subprocess.run(
            ["python3", "-c", code],
            capture_output=True, text=True, timeout=10
        )
        output = result.stdout or result.stderr or "(no output)"
        return output[:2000]   # cap output
    except subprocess.TimeoutExpired:
        return "ERROR: Execution timed out (10s limit)"
    except Exception as e:
        return f"ERROR: {e}"


# ── Summarisation ─────────────────────────────────────────────────────────────

@skill(name="summarise_text", description="Summarise a long piece of text into key bullet points")
async def summarise_text(text: str, max_points: int = 5) -> str:
    """
    In production this calls the LLM. Here we do a simple extractive summary
    to avoid circular dependency (skills → LLM → skills).
    """
    sentences = [s.strip() for s in text.replace("\n", " ").split(".") if len(s.strip()) > 20]
    selected = sentences[:max_points]
    bullets = "\n".join(f"• {s}." for s in selected)
    return f"Summary ({len(selected)} points):\n{bullets}"
