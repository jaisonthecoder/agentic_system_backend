"""
layer2_agents/specialists/pr_review_agent.py

PRReviewAgent — Reviews pull requests against AD Ports standards.

Scoring rubric (0–10 per dimension, weighted total):
  - Correctness signals (build, tests passing)        — weight 3
  - Test coverage (coverage % + quality of tests)     — weight 2
  - Architectural alignment (AD Ports CQRS standards) — weight 2
  - Security (no secrets, no CVEs, no SAST issues)    — weight 2
  - Documentation (clear PR description, comments)    — weight 1

Auto-block threshold: configurable per project (default 7.0)
Modes: advisory (post only) | partial-block (block on low confidence) | full-gate
"""
from __future__ import annotations
import json
import time
import uuid
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
from src.layer6_infrastructure.db import db


_REVIEW_PROMPT = """\
You are the AD Ports Code Review Agent.
Review the following pull request diff against AD Ports coding standards.

Score each dimension 0.0–10.0:
1. correctness_signals — does the code logic appear correct? any obvious bugs?
2. test_coverage — are there meaningful tests? is coverage adequate?
3. architectural_alignment — follows CQRS, DDD, Keycloak patterns, no layer violations?
4. security — no hardcoded secrets, no SQL injection, no insecure dependencies visible?
5. documentation — clear PR description? complex logic commented?

Also provide:
- top_issues: list of up to 5 specific problems with file/line reference if visible
- positive_notes: up to 3 things done well
- recommendation: "approve" | "request_changes" | "block"
- recommendation_reason: one sentence

Output ONLY valid JSON with these exact keys.

PR Title: {pr_title}
PR Description: {pr_description}
Diff (truncated to 8000 chars):
{diff}

AD Ports Standards Context:
- .NET 9 + CQRS (MediatR) — commands in Application layer, not controllers
- Keycloak JWT — never store tokens in cookies, always validate issuer
- Async/await mandatory — no .Result or .Wait()
- Nullable reference types enabled — no ! operator abuse
- Serilog structured logging — no Console.Write/Debug.Write in production code
- No EF Core DbContext in Application layer — repository pattern mandatory
"""


class PRReviewAgent(AutonomousAgent):
    """
    PR Review Agent — scores pull requests and optionally auto-blocks merges.
    """

    AGENT_ID = "pr-review-specialist"

    # Score weights
    WEIGHTS = {
        "correctness": 3,
        "coverage": 2,
        "architecture": 2,
        "security": 2,
        "docs": 1,
    }
    TOTAL_WEIGHT = sum(WEIGHTS.values())

    SYSTEM_PROMPT = "You are the AD Ports PR Review Specialist. Review code against AD Ports standards and score it."

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)
        self.llm = get_llm_provider()

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        ctx.input expected:
          - pr_url: str
          - pr_title: str
          - pr_description: str
          - diff: str  (git diff content)
          - project_id: str (optional)
          - threshold: float (default 7.0)
          - mode: str  advisory | partial-block | full-gate
        """
        pr_url = ctx.input.get("pr_url", "")
        pr_title = ctx.input.get("pr_title", "Pull Request")
        pr_desc = ctx.input.get("pr_description", "")
        diff = ctx.input.get("diff", "")[:8000]
        project_id = ctx.input.get("project_id")
        threshold = float(ctx.input.get("threshold", 7.0))
        mode = ctx.input.get("mode", "advisory")

        if not diff:
            return {"error": "No diff content provided"}

        # ── LLM review ────────────────────────────────────────────────────────
        try:
            prompt = _REVIEW_PROMPT.format(
                pr_title=pr_title,
                pr_description=pr_desc,
                diff=diff,
            )
            response = await self.llm.complete(
                messages=[LLMMessage(role="user", content=prompt)],
                max_tokens=2048,
            )
            import re
            raw = response.content.strip()
            match = re.search(r'\{[\s\S]*\}', raw)
            data = json.loads(match.group()) if match else {}
        except Exception as e:
            return {"error": f"LLM review failed: {e}"}

        # ── Calculate weighted score ──────────────────────────────────────────
        scores = {
            "correctness": float(data.get("correctness_signals", 5.0)),
            "coverage":    float(data.get("test_coverage", 5.0)),
            "architecture": float(data.get("architectural_alignment", 5.0)),
            "security":    float(data.get("security", 5.0)),
            "docs":        float(data.get("documentation", 5.0)),
        }

        weighted_sum = sum(scores[k] * self.WEIGHTS[k] for k in scores)
        total_score = round(weighted_sum / self.TOTAL_WEIGHT, 2)

        # ── Determine decision ────────────────────────────────────────────────
        llm_recommendation = data.get("recommendation", "request_changes")
        auto_blocked = False

        if mode == "full-gate" and total_score < threshold:
            decision = "blocked"
            auto_blocked = True
        elif mode == "partial-block" and total_score < (threshold - 1.5):
            decision = "blocked"
            auto_blocked = True
        else:
            decision = llm_recommendation if total_score >= threshold else "request_changes"

        # ── Build review comment ──────────────────────────────────────────────
        score_bar = "█" * int(total_score) + "░" * (10 - int(total_score))
        top_issues = data.get("top_issues", [])
        positives = data.get("positive_notes", [])

        comment = (
            f"## 🤖 AD Ports PR Review\n\n"
            f"**Score: {total_score}/10** `{score_bar}`\n\n"
            f"| Dimension | Score |\n|---|---|\n"
            + "".join(f"| {k.title()} | {v}/10 |\n" for k, v in scores.items())
            + f"\n**Decision:** {decision.upper()}"
            + (f" _(auto-blocked — below threshold {threshold})_" if auto_blocked else "")
            + "\n\n"
        )
        if top_issues:
            comment += "### Issues\n" + "".join(f"- {i}\n" for i in top_issues) + "\n"
        if positives:
            comment += "### Positives\n" + "".join(f"- {p}\n" for p in positives) + "\n"
        comment += f"\n_{data.get('recommendation_reason', '')}_"

        # ── Persist to DB ─────────────────────────────────────────────────────
        review_id = uuid.uuid4().hex
        if db.available:
            try:
                await db._pool.execute(
                    """INSERT INTO pr_reviews
                       (id,project_id,pr_url,score_total,score_correctness,score_coverage,
                        score_architecture,score_security,score_docs,decision,review_comment,
                        threshold,auto_blocked,created_at)
                       VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14)""",
                    review_id, project_id, pr_url,
                    total_score, scores["correctness"], scores["coverage"],
                    scores["architecture"], scores["security"], scores["docs"],
                    decision, comment, threshold, auto_blocked, time.time(),
                )
            except Exception:
                pass

        return {
            "review_id": review_id,
            "score": total_score,
            "scores": scores,
            "decision": decision,
            "auto_blocked": auto_blocked,
            "threshold": threshold,
            "mode": mode,
            "review_comment": comment,
            "top_issues": top_issues,
            "positive_notes": positives,
        }


PR_REVIEW_AGENT_DEFINITION = {
    "id": PRReviewAgent.AGENT_ID,
    "name": "PR Review Agent",
    "archetype": "autonomous",
    "icon": "🔍",
    "description": (
        "Reviews pull requests against AD Ports standards. "
        "Scores 0–10 across 5 dimensions: correctness, coverage, architecture, security, docs. "
        "Auto-blocks merges below configurable threshold in full-gate mode."
    ),
    "system_prompt": PRReviewAgent.SYSTEM_PROMPT,
    "allowed_skills": [],
    "tags": ["pr-review", "quality", "governance", "specialist"],
}
