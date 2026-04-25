"""
layer1_orchestration/intent_schema.py

StructuredIntent — the canonical data model produced by DocumentIntelligenceEngine
after analysing BRD / HLD / ICD documents.

Every downstream specialist agent reads from StructuredIntent rather than from
raw document text, ensuring a single authoritative source of truth per project.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any


@dataclass
class IntegrationPoint:
    name: str                   # e.g. "MPay"
    type: str                   # payment | identity | data | messaging | external-api
    protocol: str               # REST | gRPC | event | webhook | SOAP
    direction: str              # inbound | outbound | bidirectional
    notes: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "type": self.type, "protocol": self.protocol,
                "direction": self.direction, "notes": self.notes}


@dataclass
class NFR:
    category: str               # performance | availability | retention | scalability | security
    description: str
    value: str                  # e.g. "50 req/min", "99.9%", "7 years"

    def to_dict(self) -> dict:
        return {"category": self.category, "description": self.description, "value": self.value}


@dataclass
class StructuredIntent:
    """
    The structured representation of everything extracted from a project's
    BRD, HLD, and ICD documents.
    """
    project_name: str
    bounded_contexts: list[str]         = field(default_factory=list)
    integrations: list[IntegrationPoint] = field(default_factory=list)
    user_roles: list[str]               = field(default_factory=list)
    nfrs: list[NFR]                     = field(default_factory=list)
    compliance_scope: list[str]         = field(default_factory=list)
    tech_stack_hints: list[str]         = field(default_factory=list)
    source_files: list[str]             = field(default_factory=list)
    raw_summary: str                    = ""
    confidence: float                   = 1.0  # 0.0–1.0

    def to_dict(self) -> dict:
        return {
            "project_name": self.project_name,
            "bounded_contexts": self.bounded_contexts,
            "integrations": [i.to_dict() for i in self.integrations],
            "user_roles": self.user_roles,
            "nfrs": [n.to_dict() for n in self.nfrs],
            "compliance_scope": self.compliance_scope,
            "tech_stack_hints": self.tech_stack_hints,
            "source_files": self.source_files,
            "raw_summary": self.raw_summary,
            "confidence": self.confidence,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "StructuredIntent":
        return cls(
            project_name=d.get("project_name", "Untitled Project"),
            bounded_contexts=d.get("bounded_contexts", []),
            integrations=[
                IntegrationPoint(**i) if isinstance(i, dict) else i
                for i in d.get("integrations", [])
            ],
            user_roles=d.get("user_roles", []),
            nfrs=[NFR(**n) if isinstance(n, dict) else n for n in d.get("nfrs", [])],
            compliance_scope=d.get("compliance_scope", []),
            tech_stack_hints=d.get("tech_stack_hints", []),
            source_files=d.get("source_files", []),
            raw_summary=d.get("raw_summary", ""),
            confidence=d.get("confidence", 1.0),
        )


# ── Architectural patterns available in the portal ───────────────────────────

ARCHITECTURAL_PATTERNS = [
    {
        "id": "angular-mfe-dotnet-cqrs",
        "label": "Angular MFE + .NET CQRS + PostgreSQL",
        "description": "Nx monorepo with Native Federation, .NET 9 CQRS microservices, EF Core, PostgreSQL, AKS",
        "tags": ["angular", "dotnet", "cqrs", "postgres", "aks"],
    },
    {
        "id": "angular-mfe-dotnet-camunda",
        "label": "Angular MFE + .NET CQRS + Camunda BPM",
        "description": "Same as above but with Camunda for long-running workflow orchestration",
        "tags": ["angular", "dotnet", "cqrs", "camunda", "postgres"],
    },
    {
        "id": "react-dotnet-cqrs",
        "label": "React + .NET CQRS + PostgreSQL",
        "description": "React SPA, .NET 9 CQRS backend, EF Core, PostgreSQL",
        "tags": ["react", "dotnet", "cqrs", "postgres"],
    },
    {
        "id": "dotnet-microservices-rabbitmq",
        "label": ".NET Microservices + RabbitMQ + MassTransit",
        "description": "Event-driven microservices with inbox/outbox, MassTransit, RabbitMQ",
        "tags": ["dotnet", "rabbitmq", "masstransit", "event-driven"],
    },
    {
        "id": "dotnet-api-only",
        "label": ".NET REST API (no frontend)",
        "description": "Standalone .NET 9 REST API with Swagger, JWT, EF Core",
        "tags": ["dotnet", "api", "swagger"],
    },
    {
        "id": "legacy-migration",
        "label": "Legacy System Migration",
        "description": "Component-by-component modernization of an existing system",
        "tags": ["migration", "legacy", "modernization"],
    },
]
