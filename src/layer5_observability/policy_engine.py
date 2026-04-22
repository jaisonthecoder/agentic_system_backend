"""
layer5_observability/policy_engine.py

Mandatory guardrails: PII redaction, cost capping, content safety.
Every agent run passes through this before execution.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))
from config.settings import settings


@dataclass
class PolicyResult:
    allowed: bool
    reason: str = ""
    modified_input: str | None = None  # if PII was redacted


class PolicyEngine:
    """
    Enforces:
    - PII redaction (emails, phone numbers, credit cards)
    - Cost cap per run
    - Content safety (basic keyword filter — replace with proper model in prod)
    - Token budget enforcement
    """

    # PII patterns
    _PII_PATTERNS = [
        (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'), "[EMAIL]"),
        (re.compile(r'\b(?:\+?\d[\d\-\.\s]{7,}\d)\b'), "[PHONE]"),
        (re.compile(r'\b(?:\d[ -]?){13,16}\b'), "[CREDIT_CARD]"),
        (re.compile(r'\b\d{3}-\d{2}-\d{4}\b'), "[SSN]"),
    ]

    _BLOCKED_KEYWORDS = ["<script>", "DROP TABLE", "--", "rm -rf /", "sudo rm"]

    def check(self, input_text: str, estimated_tokens: int = 0, estimated_cost: float = 0.0) -> PolicyResult:
        # 1. Content safety
        for keyword in self._BLOCKED_KEYWORDS:
            if keyword.lower() in input_text.lower():
                return PolicyResult(allowed=False, reason=f"Blocked content: '{keyword}'")

        # 2. Cost cap
        if estimated_cost > settings.max_cost_per_run_usd:
            return PolicyResult(allowed=False, reason=f"Cost cap exceeded: ${estimated_cost:.4f} > ${settings.max_cost_per_run_usd}")

        # 3. Token budget
        if estimated_tokens > settings.max_tokens_per_run:
            return PolicyResult(allowed=False, reason=f"Token budget exceeded: {estimated_tokens} > {settings.max_tokens_per_run}")

        # 4. PII redaction
        redacted = input_text
        if settings.enable_pii_redaction:
            for pattern, replacement in self._PII_PATTERNS:
                redacted = pattern.sub(replacement, redacted)

        return PolicyResult(allowed=True, modified_input=redacted if redacted != input_text else None)


policy_engine = PolicyEngine()


# ── Eval Harness ─────────────────────────────────────────────────────────────

@dataclass
class EvalCase:
    name: str
    input: str
    expected_keywords: list[str]    # response must contain these
    forbidden_keywords: list[str] = None  # response must NOT contain these
    max_latency_ms: float = 10_000


@dataclass
class EvalResult:
    case_name: str
    passed: bool
    latency_ms: float
    score: float                    # 0.0 – 1.0
    details: str = ""


class EvalHarness:
    """
    Regression suite runner.
    Run before deploying new model versions or skill updates.
    """

    def __init__(self):
        self._cases: list[EvalCase] = []

    def register(self, case: EvalCase):
        self._cases.append(case)

    async def run_all(self, agent_runner) -> list[EvalResult]:
        results = []
        print(f"\n  🧪 Running {len(self._cases)} eval cases…")
        for case in self._cases:
            import time
            t0 = time.time()
            try:
                response = await agent_runner(case.input)
                latency = (time.time() - t0) * 1000
                passed, score, details = self._score(case, str(response), latency)
            except Exception as e:
                latency = (time.time() - t0) * 1000
                passed, score, details = False, 0.0, f"Exception: {e}"
            results.append(EvalResult(case.name, passed, latency, score, details))
            icon = "✓" if passed else "✗"
            print(f"    {icon} {case.name:40s} score={score:.2f}  {latency:.0f}ms")
        return results

    def _score(self, case: EvalCase, response: str, latency_ms: float):
        checks = []
        response_lower = response.lower()

        for kw in case.expected_keywords:
            checks.append(kw.lower() in response_lower)

        if case.forbidden_keywords:
            for kw in case.forbidden_keywords:
                checks.append(kw.lower() not in response_lower)

        checks.append(latency_ms <= case.max_latency_ms)

        score = sum(checks) / len(checks) if checks else 1.0
        passed = score >= 0.8
        details = f"{sum(checks)}/{len(checks)} checks passed"
        return passed, score, details


eval_harness = EvalHarness()
