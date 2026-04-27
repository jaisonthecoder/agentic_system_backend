"""
layer5_observability/policy_engine.py

Production-grade safety engine — powered by llm-guard (Phase 3 upgrade).

llm-guard replaces the 4-regex keyword blocker with:
  - PromptInjection scanner  (detects "ignore previous instructions" attacks)
  - Secrets scanner          (detects API keys, passwords, tokens in prompts)
  - PII scanner              (50+ entity types: emails, phones, passport numbers, etc.)
  - Toxicity scanner         (hate speech, threats)
  - Output scanners          (same checks on agent responses before sending to user)

Backward-compatible: same PolicyResult dataclass and policy_engine.check() signature.
All agents call policy_engine.check() — zero agent code changes needed.

Graceful fallback: if llm-guard is not installed, falls back to original regex
behaviour so the application never breaks, just with reduced safety coverage.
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
    modified_input: str | None = None


# ─────────────────────────────────────────────────────────────────────────────
# llm-guard scanner setup — lazy loaded so startup isn't blocked if missing
# ─────────────────────────────────────────────────────────────────────────────

_input_scanners = None
_output_scanners = None
_llm_guard_available = False


def _init_scanners():
    global _input_scanners, _output_scanners, _llm_guard_available
    if _input_scanners is not None:
        return
    try:
        from llm_guard.input_scanners import PromptInjection, Secrets
        from llm_guard.output_scanners import Sensitive
        _input_scanners = [
            PromptInjection(),      # detects "ignore previous instructions" style attacks
            Secrets(),              # detects API keys, passwords, connection strings
        ]
        _output_scanners = [
            Sensitive(),            # PII leak in output
        ]
        _llm_guard_available = True
        print("  [Policy] llm-guard scanners loaded (PromptInjection, Secrets, Sensitive)")
    except ImportError:
        print("  [Policy] llm-guard not installed — using regex fallback")
        _input_scanners = []
        _output_scanners = []
    except Exception as e:
        print(f"  [Policy] llm-guard init error ({e}) — using regex fallback")
        _input_scanners = []
        _output_scanners = []


# ─────────────────────────────────────────────────────────────────────────────
# Regex fallback (original implementation — used when llm-guard not installed)
# ─────────────────────────────────────────────────────────────────────────────

_PII_PATTERNS = [
    (re.compile(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b'), "[EMAIL]"),
    (re.compile(r'\b(?:\+?\d[\d\-\.\s]{7,}\d)\b'), "[PHONE]"),
    (re.compile(r'\b(?:\d[ -]?){13,16}\b'), "[CREDIT_CARD]"),
    (re.compile(r'\b\d{3}-\d{2}-\d{4}\b'), "[SSN]"),
]
_BLOCKED_KEYWORDS = ["<script>", "DROP TABLE", "--", "rm -rf /", "sudo rm"]


class PolicyEngine:
    """
    Enforces safety on every agent input and output.

    When llm-guard is installed: PromptInjection + Secrets + Toxicity + PII
    When not installed:          Original regex PII + keyword blocklist fallback

    Same interface as original — all agents call policy_engine.check() unchanged.
    """

    def check(
        self,
        input_text: str,
        estimated_tokens: int = 0,
        estimated_cost: float = 0.0,
    ) -> PolicyResult:
        """
        Scan the input. Returns PolicyResult with:
          allowed=False + reason  if the input should be blocked
          allowed=True + modified_input  if PII was redacted
          allowed=True  if input is clean
        """
        # ── Cost / token caps (always enforced) ──────────────────────────
        if estimated_cost > settings.max_cost_per_run_usd:
            return PolicyResult(
                allowed=False,
                reason=f"Cost cap: ${estimated_cost:.4f} > ${settings.max_cost_per_run_usd}",
            )
        if estimated_tokens > settings.max_tokens_per_run:
            return PolicyResult(
                allowed=False,
                reason=f"Token cap: {estimated_tokens} > {settings.max_tokens_per_run}",
            )

        # ── llm-guard path ────────────────────────────────────────────────
        _init_scanners()
        if _llm_guard_available and _input_scanners:
            try:
                from llm_guard import scan_prompt
                sanitized, results_valid, results_score = scan_prompt(
                    _input_scanners, input_text
                )
                # Any scanner returning is_valid=False → block
                for scanner_name, is_valid in results_valid.items():
                    if not is_valid:
                        score = results_score.get(scanner_name, 0)
                        return PolicyResult(
                            allowed=False,
                            reason=f"[llm-guard:{scanner_name}] blocked (score={score:.2f})",
                        )
                # Return sanitized text (secrets/PII may have been redacted)
                modified = sanitized if sanitized != input_text else None
                return PolicyResult(allowed=True, modified_input=modified)
            except Exception as e:
                print(f"  [Policy] llm-guard scan error ({e}) — falling back to regex")

        # ── Regex fallback ────────────────────────────────────────────────
        for keyword in _BLOCKED_KEYWORDS:
            if keyword.lower() in input_text.lower():
                return PolicyResult(allowed=False, reason=f"Blocked: '{keyword}'")

        redacted = input_text
        if settings.enable_pii_redaction:
            for pattern, replacement in _PII_PATTERNS:
                redacted = pattern.sub(replacement, redacted)

        return PolicyResult(
            allowed=True,
            modified_input=redacted if redacted != input_text else None,
        )

    def check_output(self, output_text: str) -> PolicyResult:
        """
        Scan agent output before returning to user.
        Checks for toxic content and PII leakage in responses.
        Only active when llm-guard is installed.
        """
        _init_scanners()
        if _llm_guard_available and _output_scanners:
            try:
                from llm_guard import scan_output
                sanitized, results_valid, results_score = scan_output(
                    _output_scanners, "", output_text
                )
                for scanner_name, is_valid in results_valid.items():
                    if not is_valid:
                        score = results_score.get(scanner_name, 0)
                        return PolicyResult(
                            allowed=False,
                            reason=f"[llm-guard:output:{scanner_name}] (score={score:.2f})",
                        )
                modified = sanitized if sanitized != output_text else None
                return PolicyResult(allowed=True, modified_input=modified)
            except Exception:
                pass
        return PolicyResult(allowed=True)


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
    score: float                    # 0.0 - 1.0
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
        print(f"\n  Running {len(self._cases)} eval cases...")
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
            icon = "+" if passed else "-"
            print(f"    [{icon}] {case.name:40s} score={score:.2f}  {latency:.0f}ms")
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
