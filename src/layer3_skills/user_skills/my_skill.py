import asyncio
from src.layer3_skills.registry import skill

@skill(
    name="my_skill",
    description="Describe what this skill does.",
    category="custom",
    icon="⚙️",
)
async def my_skill(input: str) -> str:
    """Replace this with your real logic."""
    return f"Result for: {input}"