"""
layer3_skills/code_generator.py

Platform-Level Code Generation Service
=======================================
This is a PLATFORM FEATURE — not tied to any single skill.

Any skill registered in the developer-tools (or similar) category that produces
file content can be invoked through this service, regardless of whether the
AgentOS backend is running locally or on a remote server.

HOW IT WORKS
------------
Skills that generate code follow a standard contract:
  - They accept an `output_dir` parameter (optional)
  - When output_dir is empty ("") → they return a JSON file tree (dry_run mode)
  - When output_dir is a real path → they write to disk directly

This service:
  1. Detects whether a skill supports code generation
  2. Invokes the skill in dry_run mode (output_dir="")
  3. Parses the returned JSON file tree
  4. Provides the file tree in three forms:
       a. dict[str, str]  → {relative_path: content}
       b. bytes           → ZIP archive (for download)
       c. list[dict]      → [{path, content}] for MCP/IDE write

SUPPORTED DELIVERY MODES
  local      - skill writes directly to disk via output_dir
  zip        - server generates ZIP, client downloads and extracts
  mcp-write  - server returns file tree JSON, IDE AI agent creates the files
  manifest   - pure JSON, for use in CI/CD or scripting

ADDING NEW SKILLS
  Any skill in any category can participate. Add its name to
  GENERATIVE_SKILL_CATEGORIES or GENERATIVE_SKILL_NAMES below.
  As long as it supports the dry_run contract (output_dir=""), it works.
"""
from __future__ import annotations

import io
import json
import zipfile
from typing import Any

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))


# ─────────────────────────────────────────────────────────────────────────────
# Which skills are "generative" (produce file trees)?
# Platform decides — not the individual skill.
# ─────────────────────────────────────────────────────────────────────────────

# Any skill in these categories is considered generative
GENERATIVE_SKILL_CATEGORIES = {
    "developer-tools",
    "infrastructure",
    "devops",
    "testing",
}

# Explicit skill names that are generative regardless of category
GENERATIVE_SKILL_NAMES = {
    "scaffold_dotnet_cqrs_service",
    "generate_dotnet_app",
    "generate_helm_chart",
    "generate_k8s_manifests",
    "generate_hpa_config",
    "generate_kong_ingress",
    "scaffold_playwright_project",
    "generate_page_object",
    "generate_api_contract_tests",
    "generate_k6_load_test",
    "generate_gitlab_pipeline",
    "create_keycloak_realm",
}

# Parameters that trigger dry-run mode when set to empty string
DRY_RUN_PARAM = "output_dir"


# ─────────────────────────────────────────────────────────────────────────────
# Result dataclass
# ─────────────────────────────────────────────────────────────────────────────

class GenerationResult:
    """Holds the result of a skill invocation in dry-run mode."""

    def __init__(
        self,
        skill_name: str,
        params: dict,
        files: dict[str, str],
        raw_result: Any = None,
    ):
        self.skill_name = skill_name
        self.params = params
        self.files = files          # {relative_path: content}
        self.raw_result = raw_result

    @property
    def file_count(self) -> int:
        return len(self.files)

    def as_manifest(self) -> list[dict]:
        """Return [{path, content}] list — for MCP/IDE write operations."""
        return [{"path": p, "content": c} for p, c in self.files.items()]

    def as_zip(self, folder_name: str = "") -> bytes:
        """Return a ZIP archive of all files."""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel_path, content in self.files.items():
                archive_path = f"{folder_name}/{rel_path}" if folder_name else rel_path
                zf.writestr(archive_path, content)
        return buf.getvalue()

    def write_to_disk(self, output_dir: str) -> dict:
        """Write all files to a local directory. Returns summary."""
        written, errors = [], []
        root = os.path.abspath(output_dir)
        for rel_path, content in self.files.items():
            full = os.path.join(root, rel_path.lstrip("/\\"))
            try:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "w", encoding="utf-8") as f:
                    f.write(content)
                written.append(rel_path)
            except Exception as exc:
                errors.append({"path": rel_path, "error": str(exc)})
        return {
            "output_dir": root,
            "files_written": len(written),
            "errors": errors,
        }


# ─────────────────────────────────────────────────────────────────────────────
# Core service
# ─────────────────────────────────────────────────────────────────────────────

class CodeGeneratorService:
    """
    Platform-level service that invokes any registered generative skill
    in dry-run mode and returns the resulting file tree.

    Usage:
        result = await code_generator.run(
            skill_name="scaffold_dotnet_cqrs_service",
            params={"service_name": "Orders", "namespace": "AdPorts.Orders",
                    "entities": "Order,OrderItem", "database": "postgres"},
        )
        zip_bytes = result.as_zip("AdPorts.Orders")
        manifest  = result.as_manifest()
    """

    def is_generative(self, skill_name: str) -> bool:
        """
        Returns True if the named skill can produce a file tree.
        Platform decides — checks category + explicit name list.
        """
        from src.layer3_skills.registry import skill_registry
        if skill_name in GENERATIVE_SKILL_NAMES:
            return True
        sk = skill_registry.get(skill_name)
        if not sk:
            return False
        return getattr(sk, "category", "") in GENERATIVE_SKILL_CATEGORIES

    def list_generative_skills(self) -> list[dict]:
        """
        List all skills the platform considers generative.
        Includes their parameter schemas so callers know what to provide.
        """
        from src.layer3_skills.registry import skill_registry
        result = []
        for name in skill_registry.list_skills():
            if not self.is_generative(name):
                continue
            sk = skill_registry.get(name)
            if not sk or sk.status == "internal":
                continue
            schema = sk.schema.get("input_schema", {})
            props = schema.get("properties", {})
            required = schema.get("required", [])
            result.append({
                "name": name,
                "description": sk.description,
                "category": getattr(sk, "category", ""),
                "parameters": [
                    {
                        "name": k,
                        "description": v.get("description", k),
                        "type": v.get("type", "string"),
                        "required": k in required,
                        "default": v.get("default", ""),
                    }
                    for k, v in props.items()
                    if k != DRY_RUN_PARAM   # hide output_dir — platform manages it
                ],
                "supports_remote": self._has_dry_run_param(sk),
                "download_url": f"/api/v1/generate/download",
                "preview_url": f"/api/v1/generate/preview",
            })
        return result

    async def run(
        self,
        skill_name: str,
        params: dict,
    ) -> GenerationResult:
        """
        Invoke a generative skill in dry-run mode and return a GenerationResult.
        Always passes output_dir="" to trigger dry-run.
        Raises ValueError if the skill is not generative or not found.
        """
        from src.layer3_skills.registry import skill_registry

        if not self.is_generative(skill_name):
            raise ValueError(
                f"Skill '{skill_name}' is not a generative skill. "
                f"Only skills in categories {GENERATIVE_SKILL_CATEGORIES} or "
                f"explicitly listed in GENERATIVE_SKILL_NAMES are supported."
            )

        sk = skill_registry.get(skill_name)
        if not sk:
            raise ValueError(f"Skill '{skill_name}' not found in registry.")

        # Inject dry-run mode: set output_dir="" if the skill supports it
        invoke_params = dict(params)
        if self._has_dry_run_param(sk):
            invoke_params[DRY_RUN_PARAM] = ""  # triggers dry-run in the skill

        # Invoke the skill
        raw = await skill_registry.invoke(skill_name, invoke_params)
        raw_str = str(raw)

        # Parse the result into a file tree
        files = self._extract_files(raw_str, skill_name)

        return GenerationResult(
            skill_name=skill_name,
            params=params,
            files=files,
            raw_result=raw,
        )

    # ── Private helpers ─────────────────────────────────────────────────────

    def _has_dry_run_param(self, sk) -> bool:
        """Check if skill accepts output_dir parameter."""
        props = sk.schema.get("input_schema", {}).get("properties", {})
        return DRY_RUN_PARAM in props

    def _extract_files(self, raw: str, skill_name: str) -> dict[str, str]:
        """
        Parse the raw skill output into a {relative_path: content} dict.

        Handles three return formats:
          1. {"mode": "dry_run", "files": {...}}   ← scaffold_dotnet_cqrs_service
          2. {"files_written": ..., ...}            ← generate_dotnet_app (needs patching)
          3. Any JSON that IS itself {path: content} at top level
        """
        if not raw or not raw.strip():
            return {}

        # Try JSON parse
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            # Plain text output — wrap as single file
            return {"output.txt": raw}

        if not isinstance(data, dict):
            return {"output.txt": raw}

        # Format 1: dry_run envelope
        if "mode" in data and data.get("mode") == "dry_run" and "files" in data:
            files = data["files"]
            if isinstance(files, dict):
                return files

        # Format 2: generate_dotnet_app patched result — files key directly
        if "files" in data and isinstance(data["files"], dict):
            return data["files"]

        # Format 3: the dict itself looks like {path: content}
        # Heuristic: all values are strings, at least one key has "/" or "."
        if all(isinstance(v, str) for v in data.values()):
            has_path_like = any("/" in k or "." in k for k in data.keys())
            if has_path_like:
                return data

        # Format 4: nested "result" or "output"
        for key in ("result", "output", "generated_files"):
            if key in data and isinstance(data[key], dict):
                return data[key]

        # Fallback: return summary as text
        return {"generation-summary.json": json.dumps(data, indent=2)}


# Singleton
code_generator = CodeGeneratorService()
