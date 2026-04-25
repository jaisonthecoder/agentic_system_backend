"""
layer2_agents/specialists/mpay_agent.py

MPay Ecosystem Agent — AD Ports payment gateway integration specialist.

Handles:
  - OAuth2 client credentials flow configuration
  - Webhook event handler scaffolding
  - Payment reconciliation job scaffolding
  - MPay API contract validation
  - Integration test generation (Playwright/xUnit)
"""
from __future__ import annotations
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer3_skills.registry import skill_registry
from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage


MPAY_INTEGRATION_PROMPT = """\
You are the AD Ports MPay Integration Specialist.
Generate a complete integration implementation between {service_name} and MPay.

The implementation must cover:
1. OAuth2 client credentials token acquisition (with caching)
2. Payment initiation API call with idempotency key
3. Webhook event handler for payment status updates
4. Reconciliation job (daily, comparing MPay ledger with internal DB)
5. Retry strategy (exponential backoff, max 3 attempts)
6. Circuit breaker pattern for MPay unavailability
7. Audit trail for all payment operations (NESA-compliant)

MPay API base: {mpay_base_url}
Client ID: {client_id} (from Key Vault)
Callback URL: {callback_url}

Output a C# code scaffold following AD Ports CQRS standards.
"""


class MPAYAgent(AutonomousAgent):
    """Specialist agent for MPay payment gateway integration."""

    AGENT_ID = "mpay-specialist"

    SYSTEM_PROMPT = """\
You are the AD Ports MPay Integration Specialist Agent.
You scaffold and validate MPay payment gateway integrations.
Always follow:
- OAuth2 client credentials — token cached for (expires_in - 60) seconds
- Idempotency keys — UUID per payment attempt, stored in DB
- Webhook signature validation — HMAC-SHA256 with shared secret from Key Vault
- Reconciliation — daily job comparing MPay API /ledger with internal payment records
- NESA audit trail — log every payment event (initiated/confirmed/failed/refunded)
"""

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)
        self.llm = get_llm_provider()

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        service_name = ctx.input.get("service_name", "PaymentService")
        mpay_base = ctx.input.get("mpay_base_url", "https://api.mpay.ae/v1")
        client_id = ctx.input.get("client_id", "")
        callback_url = ctx.input.get("callback_url", "https://api.adports.ae/webhooks/mpay")

        prompt = MPAY_INTEGRATION_PROMPT.format(
            service_name=service_name,
            mpay_base_url=mpay_base,
            client_id=client_id,
            callback_url=callback_url,
        )
        try:
            resp = await self.llm.complete(
                messages=[LLMMessage(role="user", content=prompt)],
                max_tokens=3000,
            )
            scaffold = resp.content
        except Exception as e:
            scaffold = f"LLM unavailable: {e}\n\nManual integration checklist generated."

        return {
            "agent": self.AGENT_ID,
            "service_name": service_name,
            "scaffold": scaffold,
            "integration_checklist": [
                "Register client_id/client_secret in Azure Key Vault",
                "Configure MPay webhook URL in MPay portal",
                "Set HMAC webhook signing secret in Key Vault",
                "Add MPay IP whitelist to Kong ingress rate-limit plugin",
                "Create mpay_payments table with idempotency_key UNIQUE constraint",
                "Schedule reconciliation job: every day at 02:00 UAE time",
                "Configure alerting: payment failure rate > 1% → PagerDuty",
                "Enable MPay audit log in SIEM (Splunk/Azure Sentinel)",
            ],
            "status": "completed",
        }


MPAY_AGENT_DEFINITION = {
    "id": MPAYAgent.AGENT_ID,
    "name": "MPay Integration Agent",
    "archetype": "autonomous",
    "icon": "💳",
    "description": (
        "Scaffolds MPay payment gateway integrations following AD Ports standards. "
        "Generates OAuth2 token flow, webhook handler with HMAC validation, "
        "reconciliation job, circuit breaker, and NESA-compliant audit trail."
    ),
    "system_prompt": MPAYAgent.SYSTEM_PROMPT,
    "allowed_skills": [],
    "tags": ["mpay", "payment", "ecosystem", "specialist"],
}
