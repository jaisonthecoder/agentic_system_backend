"""
layer2_agents/specialists/ba_story_agent.py

BAStoryAgent — Converts StructuredIntent into Jira epics + user stories.

For each bounded context in the intent:
  - Creates a Jira epic
  - Decomposes into user stories (As a <role>, I want <goal>, so that <benefit>)
  - Generates Gherkin acceptance criteria
  - Estimates story points
  - Scores story quality (0–10)
  - Bulk-creates in Jira via jira MCP skills
  - Saves stories to project_artifacts and jira_stories tables
"""
from __future__ import annotations
import json
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../.."))

from src.layer2_agents.base_agent import AutonomousAgent
from src.layer4_hooks.hook_engine import AgentContext
from src.layer3_skills.registry import skill_registry
from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
from src.layer6_infrastructure.db import db
import time, uuid


_STORY_DECOMPOSITION_PROMPT = """\
You are a senior BA at AD Ports Group.
Given the structured project intent below, decompose it into Jira user stories.

For EACH bounded context, produce 3–6 user stories.
Each story must follow this exact JSON structure:

{{
  "epic": "bounded context name",
  "stories": [
    {{
      "title": "As a <role>, I want <goal>, so that <benefit>",
      "description": "2-3 sentences of context",
      "acceptance_criteria": "Given <precondition>\\nWhen <action>\\nThen <expected outcome>",
      "story_points": 3,
      "labels": ["backend", "api"],
      "quality_score": 8.5
    }}
  ]
}}

quality_score is 0–10 based on: clarity of role (2), measurable acceptance (3), testability (3), scope appropriateness (2).

Project Intent:
{intent}

Output a JSON array of epic objects. ONLY JSON, no explanation.
"""


class BAStoryAgent(AutonomousAgent):
    """
    Specialist agent — BRD → Jira epics/stories decomposition.
    """

    AGENT_ID = "ba-story-specialist"

    SYSTEM_PROMPT = """\
You are the AD Ports BA/PM Story Agent.
Your mission: translate StructuredIntent into Jira-ready epics and user stories.

For every bounded context in the intent:
1. Create one Jira epic via jira_create_epic
2. Decompose into 3–6 user stories per epic
3. Each story: user role + goal + benefit format
4. Each story: Gherkin acceptance criteria (Given/When/Then)
5. Estimate story points (Fibonacci: 1,2,3,5,8,13)
6. Score story quality (0–10) — flag stories below 6 for human review
7. Link every story back to the BRD bounded context

Stories below quality score 6 are drafted but NOT published — returned for human refinement.
"""

    def __init__(self):
        super().__init__(agent_id=self.AGENT_ID, system_prompt=self.SYSTEM_PROMPT)
        self.llm = get_llm_provider()

    async def execute(self, ctx: AgentContext, trace_id: str, metrics) -> dict:
        """
        ctx.input expected:
          - project_id: str
          - intent: dict (StructuredIntent)
          - jira_project_key: str
          - publish: bool (false = draft only)
        """
        intent = ctx.input.get("intent", {})
        project_id = ctx.input.get("project_id", "")
        jira_key = ctx.input.get("jira_project_key", "")
        publish = ctx.input.get("publish", False)

        if not intent:
            return {"error": "No intent provided — run document analysis first"}

        # ── LLM decomposition ─────────────────────────────────────────────────
        try:
            prompt = _STORY_DECOMPOSITION_PROMPT.format(intent=json.dumps(intent, indent=2))
            response = await self.llm.complete(
                messages=[LLMMessage(role="user", content=prompt)],
                max_tokens=4096,
            )
            raw = response.content.strip()
            import re
            match = re.search(r'\[[\s\S]*\]', raw)
            epics_data = json.loads(match.group()) if match else []
        except Exception as e:
            return {"error": f"LLM decomposition failed: {e}"}

        # ── Process epics and stories ─────────────────────────────────────────
        created_epics = []
        draft_stories = []
        published_stories = []

        for epic_data in epics_data:
            epic_name = epic_data.get("epic", "Unnamed Epic")
            stories = epic_data.get("stories", [])

            # Create Jira epic if key configured
            epic_key = ""
            if publish and jira_key:
                epic_result = await skill_registry.run(
                    "jira_create_epic",
                    project_key=jira_key,
                    summary=epic_name,
                    description=f"Epic for {epic_name} bounded context",
                    labels="adports-generated",
                )
                # Extract key from result string
                import re as _re
                m = _re.search(r'([A-Z]+-\d+)', epic_result)
                epic_key = m.group(1) if m else ""

            for story in stories:
                quality = story.get("quality_score", 5.0)
                story_record = {
                    "id": uuid.uuid4().hex,
                    "project_id": project_id,
                    "epic_id": epic_key,
                    "title": story.get("title", ""),
                    "description": story.get("description", ""),
                    "acceptance_criteria": story.get("acceptance_criteria", ""),
                    "story_points": story.get("story_points", 3),
                    "quality_score": quality,
                    "status": "draft",
                    "labels": json.dumps(story.get("labels", [])),
                    "brd_reference": epic_name,
                }

                # Save to DB
                if db.available and project_id:
                    try:
                        await db._pool.execute(
                            """INSERT INTO jira_stories
                               (id,project_id,jira_key,epic_id,title,description,
                                acceptance_criteria,story_points,quality_score,status,labels,brd_reference,created_at,updated_at)
                               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$13)""",
                            story_record["id"], project_id, "", epic_key,
                            story_record["title"], story_record["description"],
                            story_record["acceptance_criteria"], story_record["story_points"],
                            float(quality), "draft",
                            story_record["labels"], epic_name, time.time(),
                        )
                    except Exception:
                        pass

                if quality >= 6 and publish and jira_key:
                    # Publish to Jira
                    jira_result = await skill_registry.run(
                        "jira_create_story",
                        project_key=jira_key,
                        summary=story_record["title"],
                        description=story_record["description"],
                        acceptance_criteria=story_record["acceptance_criteria"],
                        story_points=story_record["story_points"],
                        labels=",".join(story.get("labels", [])),
                        epic_key=epic_key,
                    )
                    published_stories.append({**story_record, "jira_result": jira_result})
                else:
                    draft_stories.append(story_record)

            created_epics.append({"epic": epic_name, "epic_key": epic_key, "story_count": len(stories)})

        return {
            "agent": self.AGENT_ID,
            "epics_created": len(created_epics),
            "stories_published": len(published_stories),
            "stories_drafted": len(draft_stories),
            "epics": created_epics,
            "published": published_stories,
            "drafts": draft_stories,
            "low_quality_count": sum(1 for s in draft_stories if s.get("quality_score", 10) < 6),
            "status": "completed",
            "note": "Stories with quality score < 6 are in draft — review and refine before publishing.",
        }


BA_STORY_AGENT_DEFINITION = {
    "id": BAStoryAgent.AGENT_ID,
    "name": "BA/PM Story Agent",
    "archetype": "autonomous",
    "icon": "📋",
    "description": (
        "Converts BRD structured intent into Jira-ready epics and user stories. "
        "Generates Gherkin acceptance criteria, story point estimates, and quality scores. "
        "Stories below quality threshold 6/10 are held in draft for human review."
    ),
    "system_prompt": BAStoryAgent.SYSTEM_PROMPT,
    "allowed_skills": [
        "jira_create_epic", "jira_create_story", "jira_add_comment", "jira_list_tickets",
    ],
    "tags": ["ba", "pm", "jira", "stories", "specialist"],
}
