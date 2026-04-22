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
    llm_provider: Literal["anthropic", "openai", "ollama"] = "anthropic"
    llm_model: str = "claude-opus-4-5"
    anthropic_api_key: str = Field(default="demo-key", env="ANTHROPIC_API_KEY")
    openai_api_key: str = Field(default="", env="OPENAI_API_KEY")
    ollama_base_url: str = "http://localhost:11434"

    # ── Infrastructure ───────────────────────────────────────
    redis_url: str = "redis://localhost:6379"
    postgres_url: str = "postgresql://user:pass@localhost:5432/agentdb"

    # ── Observability ────────────────────────────────────────
    otel_endpoint: str = "http://localhost:4317"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""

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

    # ── Auth ─────────────────────────────────────────────────
    keycloak_url: str = "http://localhost:8080"
    keycloak_realm: str = "agentic"
    keycloak_client_id: str = "agentic-system"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
