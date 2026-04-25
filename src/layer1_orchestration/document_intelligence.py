"""
layer1_orchestration/document_intelligence.py

DocumentIntelligenceEngine — extracts text from BRD/HLD/ICD documents
(PDF, Word, Markdown, plain text) and uses the configured LLM to produce
a StructuredIntent that every downstream specialist agent can consume.

Supported file types
────────────────────
  .pdf   → pypdf (pure Python, no system libs required)
  .docx  → python-docx
  .md, .txt, .rst → direct UTF-8 decode

Usage
─────
  engine = DocumentIntelligenceEngine()

  # Extract text from bytes
  text = engine.extract_text(file_bytes, "BRD-DGD.pdf")

  # Combine multiple files and extract structured intent via LLM
  intent = await engine.extract_intent(
      text_chunks={"BRD-DGD.pdf": text1, "HLD-DGD.docx": text2},
      project_name="Dangerous Goods Declaration",
  )
"""
from __future__ import annotations
import json
import re
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from src.layer6_infrastructure.llm_provider import get_llm_provider, LLMMessage
from src.layer1_orchestration.intent_schema import (
    StructuredIntent, IntegrationPoint, NFR,
)


# ─────────────────────────────────────────────────────────────────────────────
# Extraction prompt
# ─────────────────────────────────────────────────────────────────────────────

_INTENT_EXTRACTION_PROMPT = """\
You are a principal solution architect assistant working for AD Ports Group.

Analyse the enterprise documents below and extract a structured intent.
Return ONLY a single valid JSON object — no markdown, no explanation.

Required JSON keys
──────────────────
{
  "project_name": "string — short descriptive name for this project",
  "bounded_contexts": ["string", ...],
  "integrations": [
    {
      "name": "string — system name (e.g. MPay, SINTECE, Keycloak)",
      "type": "payment|identity|data|messaging|external-api|notification|audit",
      "protocol": "REST|gRPC|event|webhook|SOAP",
      "direction": "inbound|outbound|bidirectional",
      "notes": "string — key integration constraints or gotchas"
    }
  ],
  "user_roles": ["string", ...],
  "nfrs": [
    {
      "category": "performance|availability|retention|scalability|security|compliance",
      "description": "string",
      "value": "string — e.g. '50 req/min', '99.9%', '7 years'"
    }
  ],
  "compliance_scope": ["string", ...],
  "tech_stack_hints": ["string", ...],
  "raw_summary": "2-3 sentence plain English summary of what this project does"
}

Rules
─────
- bounded_contexts must be nouns (e.g. "Declaration", "Settlement", "Audit")
- tech_stack_hints should name specific technologies (e.g. ".NET 9", "Angular", "PostgreSQL", "Camunda")
- compliance_scope should name specific regulations (e.g. "NESA", "GDPR", "ISO-27001")
- If a field has no information in the documents, return an empty list []
- Output ONLY the JSON object, starting with { and ending with }

Documents
─────────
{documents}
"""


# ─────────────────────────────────────────────────────────────────────────────
# DocumentIntelligenceEngine
# ─────────────────────────────────────────────────────────────────────────────

class DocumentIntelligenceEngine:

    MAX_CHARS_PER_FILE = 40_000   # ~10k tokens per file — enough for most BRDs
    MAX_TOTAL_CHARS = 100_000     # hard cap before sending to LLM

    def __init__(self):
        self.llm = get_llm_provider()

    # ── Text extraction ───────────────────────────────────────────────────────

    def extract_text(self, file_bytes: bytes, filename: str) -> str:
        """Extract plain text from PDF, Word, or text files."""
        ext = os.path.splitext(filename.lower())[1]

        if ext == ".pdf":
            return self._extract_pdf(file_bytes)
        elif ext == ".docx":
            return self._extract_docx(file_bytes)
        elif ext in (".md", ".txt", ".rst", ".text"):
            return self._extract_text(file_bytes)
        else:
            # Best-effort: try UTF-8 decode
            try:
                return file_bytes.decode("utf-8", errors="replace")
            except Exception:
                return f"[Could not extract text from {filename}]"

    def _extract_pdf(self, data: bytes) -> str:
        try:
            import io
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(data))
            pages = []
            for page in reader.pages:
                text = page.extract_text() or ""
                pages.append(text)
            return "\n\n".join(pages)
        except ImportError:
            return "[pypdf not installed — pip install pypdf]"
        except Exception as e:
            return f"[PDF extraction error: {e}]"

    def _extract_docx(self, data: bytes) -> str:
        try:
            import io
            from docx import Document
            doc = Document(io.BytesIO(data))
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            return "\n\n".join(paragraphs)
        except ImportError:
            return "[python-docx not installed — pip install python-docx]"
        except Exception as e:
            return f"[Word extraction error: {e}]"

    def _extract_text(self, data: bytes) -> str:
        for enc in ("utf-8", "utf-16", "latin-1"):
            try:
                return data.decode(enc)
            except UnicodeDecodeError:
                continue
        return data.decode("utf-8", errors="replace")

    # ── Intent extraction via LLM ─────────────────────────────────────────────

    async def extract_intent(
        self,
        text_chunks: dict[str, str],   # {filename: text}
        project_name: str = "",
    ) -> StructuredIntent:
        """Send all document text to the LLM and parse the structured intent."""

        # Build combined document block with file separators
        doc_parts = []
        total = 0
        for fname, text in text_chunks.items():
            chunk = text[:self.MAX_CHARS_PER_FILE]
            total += len(chunk)
            if total > self.MAX_TOTAL_CHARS:
                doc_parts.append(f"\n--- File: {fname} (truncated) ---\n{chunk[:2000]}…")
                break
            doc_parts.append(f"\n--- File: {fname} ---\n{chunk}")

        combined = "".join(doc_parts)
        prompt = _INTENT_EXTRACTION_PROMPT.format(documents=combined)

        messages = [LLMMessage(role="user", content=prompt)]

        try:
            response = await self.llm.complete(messages=messages, max_tokens=4096)
            raw = response.content.strip()

            # Extract JSON even if model adds prose before/after
            match = re.search(r'\{[\s\S]*\}', raw)
            if not match:
                raise ValueError("No JSON object in LLM response")

            data = json.loads(match.group())
            if project_name and not data.get("project_name"):
                data["project_name"] = project_name

            intent = StructuredIntent.from_dict(data)
            intent.source_files = list(text_chunks.keys())
            return intent

        except Exception as e:
            print(f"  [DocIntelligence] LLM extraction failed: {e} — using fallback intent")
            return self._fallback_intent(text_chunks, project_name)

    # ── Fallback (no LLM or parse error) ─────────────────────────────────────

    def _fallback_intent(
        self,
        text_chunks: dict[str, str],
        project_name: str,
    ) -> StructuredIntent:
        """Return a minimal intent with what we can extract deterministically."""
        all_text = " ".join(text_chunks.values()).lower()

        # Simple keyword-based extraction as a safety net
        integrations = []
        for sys_name in ["mpay", "keycloak", "rabbitmq", "camunda", "jira",
                         "sonarqube", "gitlab", "azure", "postgres", "mongodb"]:
            if sys_name in all_text:
                integrations.append(IntegrationPoint(
                    name=sys_name.capitalize(),
                    type="external-api",
                    protocol="REST",
                    direction="bidirectional",
                ))

        tech_stack = []
        for tech in [".net", "angular", "react", "postgres", "redis",
                     "docker", "kubernetes", "helm", "terraform", "pulumi"]:
            if tech in all_text:
                tech_stack.append(tech)

        compliance = []
        for reg in ["nesa", "gdpr", "iso-27001", "pci", "hipaa"]:
            if reg in all_text:
                compliance.append(reg.upper())

        return StructuredIntent(
            project_name=project_name or "New Project",
            bounded_contexts=[],
            integrations=integrations,
            user_roles=[],
            nfrs=[],
            compliance_scope=compliance,
            tech_stack_hints=tech_stack,
            source_files=list(text_chunks.keys()),
            raw_summary="Intent extracted in fallback mode — LLM unavailable or parse error.",
            confidence=0.3,
        )


# Singleton
document_intelligence = DocumentIntelligenceEngine()
