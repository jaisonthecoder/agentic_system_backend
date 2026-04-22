"""
layer3_skills/skill_store.py

Skill Store Catalog — the persistence + discovery layer for the Skill Store.

Responsibilities:
  - Keeps a catalog of all skills (Python-native + dynamically created)
  - Persists dynamic skills (doc-imported, ui-built, openapi, ai-generated) to Postgres
  - Re-registers dynamic skills into skill_registry on startup
  - Provides browse / search / install / uninstall APIs

Python @skill-decorated functions are NEVER stored here — they self-register
at import time. The catalog enriches them with store metadata on read.

Architecture: skill_store → skill_registry (write-through on install)
              skill_store ← db              (cold persistence)
"""
from __future__ import annotations
import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Any
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─────────────────────────────────────────────────────────────────────────────
# SkillRecord — richer than SkillDefinition; lives in DB
# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class SkillRecord:
    """
    Full store metadata for one skill.
    source_type drives how it's executed at runtime.
    """
    name: str
    description: str
    category: str = "custom"
    source_type: str = "python"     # python | ui-built | openapi | doc-extracted | ai-generated | mcp
    icon: str = "⚙️"
    version: str = "1.0.0"
    status: str = "active"          # active | draft | deprecated
    connector_id: str | None = None
    tags: list[str] = field(default_factory=list)
    parameters: list[dict] = field(default_factory=list)   # [{name, type, required, description}]
    implementation: dict = field(default_factory=dict)      # {type, path, method, body_template, prompt, steps}
    install_count: int = 0
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def to_schema(self) -> dict:
        """Build the LLM tool schema from parameters."""
        props = {}
        required = []
        for p in self.parameters:
            props[p["name"]] = {
                "type": p.get("type", "string"),
                "description": p.get("description", p["name"]),
            }
            if p.get("enum"):
                props[p["name"]]["enum"] = p["enum"]
            if p.get("required", True):
                required.append(p["name"])
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": props,
                "required": required,
            },
        }

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


# ─────────────────────────────────────────────────────────────────────────────
# SkillStoreCatalog
# ─────────────────────────────────────────────────────────────────────────────

# Category metadata for display
CATEGORIES = [
    {"id": "developer-tools", "label": "Developer Tools",  "icon": "🛠️"},
    {"id": "communication",   "label": "Communication",    "icon": "💬"},
    {"id": "data",            "label": "Data & Analytics", "icon": "📊"},
    {"id": "ai",              "label": "AI & ML",          "icon": "🤖"},
    {"id": "cloud",           "label": "Cloud & Infra",    "icon": "☁️"},
    {"id": "custom",          "label": "Custom",           "icon": "⚙️"},
]

SOURCE_ICONS = {
    "python":        "🐍",
    "ui-built":      "🖱️",
    "openapi":       "🔗",
    "doc-extracted": "📄",
    "ai-generated":  "✨",
    "mcp":           "🔌",
}


class SkillStoreCatalog:
    """
    Manages all skill records for the store UI.
    Dynamic skills (non-Python) are persisted in Postgres.
    On startup, loads them and re-registers in skill_registry.
    """

    def __init__(self):
        self._dynamic: dict[str, SkillRecord] = {}   # name → SkillRecord (non-Python only)

    # ── Startup ───────────────────────────────────────────────────────────────

    async def bootstrap(self):
        """
        Called at API startup.
        Loads all dynamic skills from Postgres and re-registers them
        in the skill_registry so agents can use them immediately.
        """
        from src.layer6_infrastructure.db import db
        from src.layer3_skills.registry import skill_registry, SkillDefinition
        from src.layer3_skills.dynamic_runner import DynamicSkillRunner

        if not db.available:
            print("  [SkillStore] Postgres unavailable — skipping dynamic skill restore")
            return

        rows = await db.list_skill_catalog()
        runner = DynamicSkillRunner()
        restored = 0
        for row in rows:
            try:
                record = _row_to_record(row)
                self._dynamic[record.name] = record
                # Re-register as a dynamic wrapper in skill_registry
                fn = runner.make_fn(record)
                skill_registry.register(SkillDefinition(
                    name=record.name,
                    description=record.description,
                    fn=fn,
                    schema=record.to_schema(),
                    version=record.version,
                    category=record.category,
                    source_type=record.source_type,
                    icon=record.icon,
                    connector_id=record.connector_id,
                    tags=record.tags,
                    status=record.status,
                ))
                restored += 1
            except Exception as e:
                print(f"  [SkillStore] Failed to restore skill '{row.get('name')}': {e}")
        print(f"  [SkillStore] {restored} dynamic skill(s) restored from Postgres")

    # ── Browse / Search ───────────────────────────────────────────────────────

    def browse(
        self,
        category: str | None = None,
        source_type: str | None = None,
        search: str | None = None,
        installed_only: bool = False,
    ) -> list[dict]:
        """
        Return the full skill catalog (Python + dynamic) with store metadata.
        Merges skill_registry entries (Python skills) with SkillRecord store metadata.
        """
        from src.layer3_skills.registry import skill_registry

        all_skills: list[dict] = []

        # 1. Python skills — always present, augmented with source_type
        #    Internal sub-skills (status='internal') are excluded from the store
        for sd in skill_registry.list_skills_full(include_internal=False):
            name = sd["name"]
            # If a dynamic record also exists with this name, the dynamic record wins
            if name in self._dynamic:
                continue
            sd["installed"] = True
            sd["install_count"] = 0
            all_skills.append(sd)

        # 2. Dynamic skills (doc-imported, openapi, ui-built, ai-generated)
        for rec in self._dynamic.values():
            sd = rec.to_dict()
            sd["installed"] = True   # dynamic skills are always installed
            all_skills.append(sd)

        # Apply filters
        if category:
            all_skills = [s for s in all_skills if s.get("category") == category]
        if source_type:
            all_skills = [s for s in all_skills if s.get("source_type") == source_type]
        if search:
            q = search.lower()
            all_skills = [
                s for s in all_skills
                if q in s["name"].lower() or q in (s.get("description") or "").lower()
                or any(q in t.lower() for t in s.get("tags", []))
            ]

        return all_skills

    def get(self, name: str) -> dict | None:
        """Get full detail of one skill."""
        from src.layer3_skills.registry import skill_registry
        if name in self._dynamic:
            return self._dynamic[name].to_dict()
        sd = skill_registry.get(name)
        if sd:
            return {
                "name": sd.name, "description": sd.description, "version": sd.version,
                "category": sd.category, "source_type": sd.source_type, "icon": sd.icon,
                "connector_id": sd.connector_id, "tags": sd.tags, "status": sd.status,
                "params": list(sd.schema.get("input_schema", {}).get("properties", {}).keys()),
                "parameters": [
                    {"name": k, "type": v.get("type", "string"), "required": k in sd.schema.get("input_schema", {}).get("required", []), "description": v.get("description", "")}
                    for k, v in sd.schema.get("input_schema", {}).get("properties", {}).items()
                ],
                "schema": sd.schema, "installed": True,
            }
        return None

    # ── Install ───────────────────────────────────────────────────────────────

    async def install(self, record: SkillRecord) -> dict:
        """
        Install a dynamic skill:
          1. Persist to Postgres
          2. Register in skill_registry with a DynamicSkillRunner wrapper
        Returns the installed skill dict.
        """
        from src.layer6_infrastructure.db import db
        from src.layer3_skills.registry import skill_registry, SkillDefinition
        from src.layer3_skills.dynamic_runner import DynamicSkillRunner

        record.updated_at = time.time()

        # Persist
        await db.upsert_skill_catalog(record.to_dict())

        # Register runtime wrapper
        runner = DynamicSkillRunner()
        fn = runner.make_fn(record)
        skill_registry.register(SkillDefinition(
            name=record.name,
            description=record.description,
            fn=fn,
            schema=record.to_schema(),
            version=record.version,
            category=record.category,
            source_type=record.source_type,
            icon=record.icon,
            connector_id=record.connector_id,
            tags=record.tags,
            status=record.status,
        ))

        self._dynamic[record.name] = record
        print(f"  [SkillStore] Installed '{record.name}' ({record.source_type})")
        return record.to_dict()

    async def install_many(self, records: list[SkillRecord]) -> list[dict]:
        return [await self.install(r) for r in records]

    # ── Uninstall ─────────────────────────────────────────────────────────────

    async def uninstall(self, name: str):
        """Remove a dynamic skill. Python skills cannot be uninstalled."""
        if name not in self._dynamic:
            raise ValueError(f"'{name}' is a Python built-in skill and cannot be uninstalled from the UI.")
        from src.layer6_infrastructure.db import db
        from src.layer3_skills.registry import skill_registry
        await db.delete_skill_catalog(name)
        skill_registry.unregister(name)
        del self._dynamic[name]
        print(f"  [SkillStore] Uninstalled '{name}'")

    # ── Metadata ─────────────────────────────────────────────────────────────

    def categories(self) -> list[dict]:
        return CATEGORIES

    def source_icons(self) -> dict:
        return SOURCE_ICONS


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _row_to_record(row: dict) -> SkillRecord:
    return SkillRecord(
        name=row["name"],
        description=row["description"],
        category=row.get("category", "custom"),
        source_type=row.get("source_type", "python"),
        icon=row.get("icon", "⚙️"),
        version=row.get("version", "1.0.0"),
        status=row.get("status", "active"),
        connector_id=row.get("connector_id"),
        tags=_json_field(row.get("tags"), []),
        parameters=_json_field(row.get("parameters"), []),
        implementation=_json_field(row.get("implementation"), {}),
        install_count=row.get("install_count", 0),
        created_at=row.get("created_at", time.time()),
        updated_at=row.get("updated_at", time.time()),
    )


def _json_field(val, default):
    if val is None:
        return default
    if isinstance(val, str):
        try:
            return json.loads(val)
        except Exception:
            return default
    return val


# Singleton
skill_store = SkillStoreCatalog()
