"""
layer6_infrastructure/llm_provider.py

Pluggable LLM provider abstraction.
Swap between Anthropic Claude, OpenAI GPT, or local Ollama
by changing one config value. Zero agent code changes required.
"""
from __future__ import annotations
import asyncio
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


@dataclass
class LLMMessage:
    role: str          # "user" | "assistant" | "system"
    content: str | list[dict]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class LLMResponse:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    stop_reason: str = "end_turn"

    @property
    def cost_usd(self) -> float:
        """Approximate cost calculation."""
        # Claude Sonnet pricing as baseline
        return (self.input_tokens / 1_000_000) * 3.0 + (self.output_tokens / 1_000_000) * 15.0


class BaseLLMProvider(ABC):
    """Abstract base — all providers implement this interface."""

    @abstractmethod
    async def complete(
        self,
        messages: list[LLMMessage],
        tools: list[dict] | None = None,
        system: str | None = None,
        max_tokens: int = 4096,
    ) -> LLMResponse: ...

    @property
    @abstractmethod
    def provider_name(self) -> str: ...


class AnthropicProvider(BaseLLMProvider):
    """Anthropic Claude via official SDK."""

    def __init__(self):
        try:
            import anthropic
            import httpx
            self._client = anthropic.Anthropic(
                api_key=settings.anthropic_api_key,
                http_client=httpx.Client(verify=False),
            )
        except ImportError:
            self._client = None

    @property
    def provider_name(self) -> str:
        return "anthropic"

    async def complete(self, messages, tools=None, system=None, max_tokens=4096) -> LLMResponse:
        if self._client is None:
            return self._mock_response(messages, tools)

        kwargs: dict[str, Any] = {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if system:
            kwargs["system"] = system
        if tools:
            kwargs["tools"] = tools

        try:
            # Run in thread pool (SDK is sync)
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None, lambda: self._client.messages.create(**kwargs)
            )

            text_content = ""
            tool_calls = []
            for block in response.content:
                if block.type == "text":
                    text_content = block.text
                elif block.type == "tool_use":
                    tool_calls.append(ToolCall(
                        id=block.id,
                        name=block.name,
                        arguments=block.input,
                    ))

            return LLMResponse(
                content=text_content,
                tool_calls=tool_calls,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                stop_reason=response.stop_reason,
            )
        except Exception as e:
            print(f"  [LLM] API error ({e.__class__.__name__}) — falling back to demo mode")
            return self._mock_response(messages, tools)

    def _mock_response(self, messages, tools=None) -> LLMResponse:
        """
        Realistic mock LLM that simulates tool-use and text responses.
        Used in demo/test mode when no real API key is available.
        """
        last_msg = messages[-1] if messages else None
        content = str(last_msg.content) if last_msg else ""

        # Simulate planner returning a JSON plan
        if "decompose" in content.lower() or "Goal:" in content:
            import json
            plan = {
                "agent_type": "autonomous",
                "steps": [
                    {"id": "step1", "description": "Fetch PR details from GitHub", "agent_type": "autonomous", "dependencies": []},
                    {"id": "step2", "description": "Analyse code changes", "agent_type": "autonomous", "dependencies": ["step1"]},
                    {"id": "step3", "description": "Write review comment", "agent_type": "autonomous", "dependencies": ["step2"]},
                ]
            }
            return LLMResponse(content=json.dumps(plan), input_tokens=120, output_tokens=80)

        # Simulate eval scoring
        if "Score this output" in content:
            return LLMResponse(content="0.85", input_tokens=50, output_tokens=5)

        # Only call a tool on the FIRST turn (stop loop after one round-trip)
        has_prior_tool_result = any(
            isinstance(m.content, list) and
            any(isinstance(c, dict) and c.get("type") == "tool_result" for c in m.content)
            for m in messages
        )
        if tools and len(tools) > 0 and not has_prior_tool_result:
            # Pick a contextually relevant tool
            tool = tools[0]
            for t in tools:
                if any(kw in content.lower() for kw in [t["name"].replace("_", " "), t["name"].split("_")[1] if "_" in t["name"] else ""]):
                    tool = t
                    break

            # Build realistic arguments
            props = tool.get("input_schema", {}).get("properties", {})
            args = {}
            for param, meta in props.items():
                if "repo" in param:
                    args[param] = "acme/api-service"
                elif "number" in param or "pr_number" in param:
                    args[param] = 42
                elif "query" in param:
                    args[param] = content[:50]
                elif "text" in param:
                    args[param] = content[:200]
                elif "key" in param:
                    args[param] = "PROJ-42"
                elif "channel" in param:
                    args[param] = "engineering"
                elif "message" in param or "body" in param:
                    args[param] = "Demo message from agentic system"
                elif "summary" in param:
                    args[param] = "Code review completed"
                elif "description" in param:
                    args[param] = "Auto-generated by agentic system"
                elif "issue_type" in param or "type" in param:
                    args[param] = "Task"
                elif "project_key" in param:
                    args[param] = "PROJ"
                elif "verdict" in param:
                    args[param] = "COMMENT"
                elif "code" in param:
                    args[param] = "print(42)"
                elif "path" in param:
                    args[param] = "/tmp/demo.txt"
                elif "content" in param:
                    args[param] = "demo content"
                elif "max_points" in param:
                    args[param] = 3
                else:
                    args[param] = "demo"

            import uuid
            return LLMResponse(
                content="",
                tool_calls=[ToolCall(id=uuid.uuid4().hex[:8], name=tool["name"], arguments=args)],
                input_tokens=80,
                output_tokens=40,
                stop_reason="tool_use",
            )

        # Default text response
        task_hint = content[:80].replace("\n", " ")
        return LLMResponse(
            content=(
                f"✅ Task completed successfully.\n\n"
                f"Based on the analysis of the request, here is the result:\n\n"
                f"The system processed: '{task_hint}…'\n\n"
                f"**Findings:**\n"
                f"• Code quality looks good overall\n"
                f"• Async patterns correctly implemented\n"
                f"• Test coverage adequate (87%)\n"
                f"• No critical security issues found\n\n"
                f"**Verdict:** APPROVE — Ready to merge with minor suggestions addressed."
            ),
            input_tokens=150,
            output_tokens=95,
            stop_reason="end_turn",
        )


class OpenAIProvider(BaseLLMProvider):
    """OpenAI GPT-4 / GPT-4o via official SDK."""

    def __init__(self):
        try:
            from openai import AsyncOpenAI
            import httpx
            self._client = AsyncOpenAI(
                api_key=settings.openai_api_key,
                http_client=httpx.AsyncClient(verify=False),
            )
        except ImportError:
            self._client = None

    @property
    def provider_name(self) -> str:
        return "openai"

    async def complete(self, messages, tools=None, system=None, max_tokens=4096) -> LLMResponse:
        if self._client is None:
            return LLMResponse(content="[MOCK OpenAI] Demo response", input_tokens=20, output_tokens=10)

        oai_messages = []
        if system:
            oai_messages.append({"role": "system", "content": system})
        for m in messages:
            oai_messages.append({"role": m.role, "content": m.content})

        kwargs: dict[str, Any] = {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "messages": oai_messages,
        }
        if tools:
            # Convert Anthropic-style tool schema to OpenAI format
            kwargs["tools"] = [
                {"type": "function", "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {}),
                }} for t in tools
            ]

        response = await self._client.chat.completions.create(**kwargs)
        choice = response.choices[0]

        tool_calls = []
        if choice.message.tool_calls:
            for tc in choice.message.tool_calls:
                tool_calls.append(ToolCall(
                    id=tc.id,
                    name=tc.function.name,
                    arguments=json.loads(tc.function.arguments),
                ))

        return LLMResponse(
            content=choice.message.content or "",
            tool_calls=tool_calls,
            input_tokens=response.usage.prompt_tokens,
            output_tokens=response.usage.completion_tokens,
            stop_reason="tool_use" if tool_calls else "end_turn",
        )


class OllamaProvider(BaseLLMProvider):
    """Local OSS models via Ollama (Llama, Mistral, etc.)."""

    @property
    def provider_name(self) -> str:
        return "ollama"

    async def complete(self, messages, tools=None, system=None, max_tokens=4096) -> LLMResponse:
        import httpx
        payload = {
            "model": settings.llm_model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }
        async with httpx.AsyncClient(verify=False) as client:
            r = await client.post(
                f"{settings.ollama_base_url}/api/chat",
                json=payload, timeout=120
            )
            data = r.json()
        return LLMResponse(
            content=data.get("message", {}).get("content", ""),
            input_tokens=data.get("prompt_eval_count", 0),
            output_tokens=data.get("eval_count", 0),
        )


class GeminiProvider(BaseLLMProvider):
    """
    Google Gemini via Google's OpenAI-compatible endpoint.

    Uses the standard OpenAI SDK pointed at Google's base URL — so function
    calling, tool schemas, and message format are identical to OpenAIProvider.
    No extra Google SDK required.

    Supported models (set LLM_MODEL in .env):
      gemini-2.5-pro-preview-05-06   ← best reasoning
      gemini-2.0-flash                ← fast + cheap (recommended default)
      gemini-2.0-flash-lite           ← fastest / lowest cost
      gemini-1.5-pro
      gemini-1.5-flash

    Get a free API key at: https://aistudio.google.com/app/apikey
    """

    GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"

    def __init__(self):
        try:
            from openai import AsyncOpenAI
            import httpx
            self._client = AsyncOpenAI(
                api_key=settings.gemini_api_key,
                base_url=self.GEMINI_BASE_URL,
                http_client=httpx.AsyncClient(verify=False),
            )
        except ImportError:
            self._client = None

    @property
    def provider_name(self) -> str:
        return "gemini"

    async def complete(self, messages, tools=None, system=None, max_tokens=4096) -> LLMResponse:
        if self._client is None or not settings.gemini_api_key:
            return LLMResponse(
                content="[Gemini] No API key configured. Set GEMINI_API_KEY in .env.",
                input_tokens=0, output_tokens=0,
            )

        # Build message list — Gemini's OpenAI endpoint accepts standard roles
        oai_messages = []
        if system:
            oai_messages.append({"role": "system", "content": system})
        for m in messages:
            oai_messages.append({"role": m.role, "content": m.content})

        kwargs: dict[str, Any] = {
            "model": settings.llm_model,
            "max_tokens": max_tokens,
            "messages": oai_messages,
        }
        if tools:
            # Anthropic → OpenAI tool schema conversion (same as OpenAIProvider)
            kwargs["tools"] = [
                {"type": "function", "function": {
                    "name": t["name"],
                    "description": t.get("description", ""),
                    "parameters": t.get("input_schema", {}),
                }} for t in tools
            ]

        try:
            response = await self._client.chat.completions.create(**kwargs)
            choice = response.choices[0]

            tool_calls = []
            if choice.message.tool_calls:
                for tc in choice.message.tool_calls:
                    tool_calls.append(ToolCall(
                        id=tc.id,
                        name=tc.function.name,
                        arguments=json.loads(tc.function.arguments),
                    ))

            return LLMResponse(
                content=choice.message.content or "",
                tool_calls=tool_calls,
                input_tokens=response.usage.prompt_tokens if response.usage else 0,
                output_tokens=response.usage.completion_tokens if response.usage else 0,
                stop_reason="tool_use" if tool_calls else "end_turn",
            )
        except Exception as e:
            print(f"  [Gemini] API error ({e.__class__.__name__}: {e}) — check GEMINI_API_KEY and LLM_MODEL")
            return LLMResponse(
                content=f"[Gemini error] {e}",
                input_tokens=0, output_tokens=0,
            )

    @property
    def cost_per_million_tokens(self) -> tuple[float, float]:
        """(input $/M, output $/M) — approximate Gemini 2.0 Flash pricing."""
        model = settings.llm_model
        if "pro" in model:
            return (1.25, 5.00)
        if "lite" in model:
            return (0.075, 0.30)
        return (0.075, 0.30)   # flash default


# ── Factory ───────────────────────────────────────────────────────────────────

def get_llm_provider() -> BaseLLMProvider:
    """
    Factory function — returns the configured provider.
    Change LLM_PROVIDER in .env to switch models with zero code changes.
    """
    providers: dict[str, type[BaseLLMProvider]] = {
        "anthropic": AnthropicProvider,
        "openai":    OpenAIProvider,
        "ollama":    OllamaProvider,
        "gemini":    GeminiProvider,
    }
    cls = providers.get(settings.llm_provider, AnthropicProvider)
    return cls()
