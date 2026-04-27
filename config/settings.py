"""
config/settings.py
Central configuration — reads from environment / .env file.
"""
from pydantic_settings import BaseSettings
from pydantic import Field
from typing import Literal
import os
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))


class Settings(BaseSettings):
    # ── LLM ─────────────────────────────────────────────────
    llm_provider: Literal["anthropic", "openai", "ollama", "gemini", "azure", "bedrock"] = "anthropic"
    llm_model: str = "claude-opus-4-5"
    anthropic_api_key: str = Field(default="demo-key", env="ANTHROPIC_API_KEY")
    openai_api_key: str = Field(default="", env="OPENAI_API_KEY")
    gemini_api_key: str = Field(default="", env="GEMINI_API_KEY")
    ollama_base_url: str = "http://localhost:11434"

    # ── LiteLLM Fallback Cascade (Phase 1) ──────────────────
    # Comma-separated list of fallback models tried in order when primary fails.
    # Example: "gpt-4o-mini,gemini/gemini-2.0-flash"
    # Leave empty to use auto-detected fallbacks from configured API keys.
    llm_fallback_cascade: str = Field(default="", env="LLM_FALLBACK_CASCADE")

    # ── Infrastructure ───────────────────────────────────────
    redis_url: str = "redis://localhost:6379"
    postgres_url: str = "postgresql://user:pass@localhost:5432/agentdb"

    # ── Observability ────────────────────────────────────────
    otel_endpoint: str = "http://localhost:4317"
    langfuse_public_key: str = Field(default="", env="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str = Field(default="", env="LANGFUSE_SECRET_KEY")
    langfuse_host: str = Field(default="https://cloud.langfuse.com", env="LANGFUSE_HOST")

    # ── Connectors ───────────────────────────────────────────
    github_token: str = ""
    jira_url: str = ""
    jira_token: str = ""
    slack_bot_token: str = ""

    # ── MCP Servers ──────────────────────────────────────────
    # Comma-separated list of MCP server names to auto-connect at startup.
    # Each enabled server needs its own token/config above.
    # Options: filesystem, github, postgres, slack, brave-search, puppeteer
    mcp_enabled_servers: str = "filesystem"
    mcp_filesystem_root: str = ""   # root path exposed to filesystem MCP server
    brave_api_key: str = Field(default="", env="BRAVE_API_KEY")

    # ── Governance ───────────────────────────────────────────
    max_cost_per_run_usd: float = 0.50
    max_tokens_per_run: int = 100_000
    enable_pii_redaction: bool = True

    # ── Phase 5: LangGraph feature flag ──────────────────────
    # Set to True to use LangGraph stateful execution graph.
    # Set to False (default) to use the original linear orchestrator loop.
    # Requires: pip install langgraph langchain-core
    use_langgraph: bool = Field(default=False, env="USE_LANGGRAPH")

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
