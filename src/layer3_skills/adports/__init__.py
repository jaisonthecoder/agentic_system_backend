"""
layer3_skills/adports/__init__.py
AD Ports-specific skill packages — auto-imported at startup.

Also auto-registers each adports skill group as a SkillPack so they appear
in the Skill Pack Distribution system (install_skill_pack MCP tool + ZIP download).
"""

def _register_adports_packs():
    """
    Sync each registered SkillGroup into the SkillPackRegistry so that
    any group added in the future is automatically installable as a skill pack.
    Called once at import time after all adports skills are loaded.
    """
    try:
        from src.layer3_skills.registry import skill_group_registry
        from src.layer3_skills.skill_pack import skill_pack_registry, SkillPack

        for group_dict in skill_group_registry.list_groups():
            pack_id = group_dict["id"]
            if skill_pack_registry.get(pack_id):
                continue   # already registered (builtin pack takes priority)
            pack = SkillPack(
                id=pack_id,
                label=group_dict["label"],
                description=group_dict.get("description", f"{group_dict['label']} skills"),
                icon=group_dict.get("icon", "📦"),
                category=group_dict.get("category", "custom"),
                tags=group_dict.get("tags", []),
                skill_names=group_dict.get("members", []),
                version=group_dict.get("version", "1.0.0"),
            )
            skill_pack_registry.register(pack)
    except Exception:
        pass   # never block startup
