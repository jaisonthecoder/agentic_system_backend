# AgentOS Platform — User Guide

> Version 1.0 | Production Reference

---

## Table of Contents

1. [Overview](#1-overview)
2. [Quick Start](#2-quick-start)
3. [Architecture](#3-architecture)
4. [Admin Configuration](#4-admin-configuration)
5. [LLM Provider Setup](#5-llm-provider-setup)
6. [Connectors](#6-connectors)
7. [MCP & IDE Setup](#7-mcp--ide-setup)
8. [Running Agents](#8-running-agents)
9. [Skills & Skill Store](#9-skills--skill-store)
10. [Skill Packs — IDE Installation](#10-skill-packs--ide-installation)
11. [Code Generation](#11-code-generation)
12. [Clarification Flow](#12-clarification-flow)
13. [Projects & AI Pipeline](#13-projects--ai-pipeline)
14. [Agent Store](#14-agent-store)
15. [PR Review Agent](#15-pr-review-agent)
16. [Feedback & Memory](#16-feedback--memory)
17. [Observability](#17-observability)
18. [Full API Reference](#18-full-api-reference)
19. [Environment Variables](#19-environment-variables)
20. [Deployment](#20-deployment)

---

## 1. Overview

AgentOS is a **centralized, remote-hosted AI agent platform** that exposes skills, agents, and code generation to any IDE (VS Code, Cursor, Windsurf, Codex, Claude Code) and development team through a unified 7-layer architecture.

### What It Does

| Capability | Description |
|---|---|
| **AI Agent Execution** | Run autonomous, assistant, pipeline, and event-driven agents via REST API or IDE chat |
| **Skill Store** | 35+ pre-built skills for GitHub, GitLab, Jira, Keycloak, Helm, Playwright, .NET, and more |
| **Code Generation** | Generate complete .NET CQRS solutions, Helm charts, Playwright tests — downloadable as ZIP from any IDE |
| **Skill Packs** | Install skill definition files into VS Code, Cursor, Windsurf, Codex, and Claude in one command |
| **MCP Server** | Every skill appears as a native tool in your IDE via the Model Context Protocol |
| **Governance** | PII redaction, cost limits, role-based access, human-in-the-loop approval, audit trails |
| **Observability** | Real-time metrics, Langfuse traces, user feedback analytics, semantic memory |
| **PR Review Agent** | Automated pull request review with configurable quality thresholds and merge gating |

### Supported LLM Providers

- Anthropic Claude (recommended: `claude-opus-4-5`)
- OpenAI GPT-4 / GPT-4o
- Google Gemini
- Azure OpenAI
- AWS Bedrock
- Ollama (local models)

### Platform Architecture — 7 Layers

```
Layer 0  →  Interface        REST API, CLI, MCP Server, Webhooks
Layer 1  →  Orchestration    Goal planning, routing, clarification, document intelligence
Layer 2  →  Agent Runtime    Autonomous, Assistant, Pipeline, Event-driven agents
Layer 3  →  Skills & Tools   Skill registry, store, builder, packs, code generator
Layer 4  →  Hooks            Pre/mid/post lifecycle hooks — auth, rate-limit, audit
Layer 5  →  Observability    Metrics, traces, policy engine, evaluation
Layer 6  →  Infrastructure   LLM providers, Redis, Postgres, MCP clients, vector store
```

---

## 2. Quick Start

### Prerequisites

- Python 3.11+
- PostgreSQL 15+ (or Docker)
- Redis 7+ (or Docker)
- At least one LLM API key

### Installation

```bash
cd agentic-system
pip install -r requirements.txt
```

### Configure Environment

```bash
cp config/.env.example config/.env
```

Edit `config/.env` with your credentials:

```env
# Minimum required:
ANTHROPIC_API_KEY=sk-ant-api03-...
POSTGRES_URL=postgresql://user:pass@localhost:5432/agentdb
REDIS_URL=redis://localhost:6379

# LLM selection:
LLM_PROVIDER=anthropic
LLM_MODEL=claude-opus-4-5
```

### Start the Server

```bash
# Development
uvicorn src.layer0_interface.api:app --reload --host 0.0.0.0 --port 8000

# Production
docker-compose up -d
```

### Verify

```bash
curl http://localhost:8000/health
# {"status":"ok","redis":true,"postgres":true,"skills":35}
```

Open interactive API docs: http://localhost:8000/docs

### First Agent Run

```bash
curl -X POST http://localhost:8000/api/v1/run \
  -H "Content-Type: application/json" \
  -d '{"goal": "Search for the latest React 19 features"}'
```

---

## 3. Architecture

### Request Flow

```
Developer (IDE / UI / API)
    ↓
Layer 0 — REST API / MCP Server / CLI / Webhook
    ↓
Layer 1 — Orchestration Engine
          ├── Goal Planner (LLM-powered decomposition)
          ├── Clarification Engine (missing parameter detection)
          ├── Agent Router (type selection)
          └── Document Intelligence (requirements analysis)
    ↓
Layer 2 — Agent Runtime
          ├── Autonomous Agent (long-running, unattended)
          ├── Assistant Agent (interactive Q&A)
          ├── Pipeline Agent (deterministic multi-step)
          └── Event-Driven Agent (webhook-triggered)
    ↓
Layer 3 — Skill Execution
          ├── Built-in Skills (file, search, python)
          ├── Connector Skills (GitHub, GitLab, Jira, Slack)
          ├── Generative Skills (code, charts, manifests)
          └── Custom Skills (user-defined, OpenAPI, Python)
    ↓
Layer 4 — Hooks (auth, rate-limit, audit, cache)
    ↓
Layer 5 — Observability (traces, metrics, policy)
    ↓
Layer 6 — Infrastructure (LLM, Redis, Postgres, Vector Store)
```

### Agent Types

| Type | When Used | Example |
|---|---|---|
| `autonomous` | Long-running, unattended work | Generate .NET service, scaffold project |
| `assistant` | Interactive Q&A or explanation | Explain code, answer questions |
| `pipeline` | Deterministic multi-step workflows | PR review: fetch → analyze → post |
| `event` | Reactive to system events | Webhook-triggered CI/CD reactions |

### How Skills Are Exposed

1. **Python `@skill` decorator** — auto-generates JSON tool schema from type annotations
2. **Skill Registry** — central registry, all skills available to every agent
3. **MCP Server** — every skill becomes a native IDE tool via SSE transport
4. **REST API** — skills callable directly via `/api/v1/run`
5. **Skill Store** — browsable marketplace with search, install, and test

---

## 4. Admin Configuration

Administrators configure LLM providers, connectors, governance policies, and MCP server connections. These settings affect all platform users.

### Minimum Required Settings

```env
# config/.env
ANTHROPIC_API_KEY=sk-ant-api03-...   # or OPENAI_API_KEY / GEMINI_API_KEY
POSTGRES_URL=postgresql://user:pass@localhost:5432/agentdb
REDIS_URL=redis://localhost:6379
LLM_PROVIDER=anthropic
LLM_MODEL=claude-opus-4-5
```

### Switch LLM at Runtime (No Restart)

```bash
curl -X POST http://localhost:8000/api/v1/config/llm \
  -H "Content-Type: application/json" \
  -d '{"provider": "openai", "model": "gpt-4o", "api_key": "sk-..."}'
```

### Governance Configuration

```env
MAX_COST_PER_RUN_USD=0.50       # Block runs exceeding this cost
MAX_TOKENS_PER_RUN=100000       # Token cap per agent run
ENABLE_PII_REDACTION=true       # Auto-redact PII from LLM inputs
```

### Coding Standards

Define organization-wide standards enforced in all generated code:

```bash
# Add a standard
curl -X POST http://localhost:8000/api/v1/standards \
  -H "Content-Type: application/json" \
  -d '{
    "name": "AD Ports C# Style",
    "content": "Always use nullable reference types. Use record types for DTOs. Follow Clean Architecture.",
    "applies_to": "csharp"
  }'

# List all standards
GET /api/v1/standards

# Delete a standard
DELETE /api/v1/standards/{standard_id}
```

---

## 5. LLM Provider Setup

### Anthropic Claude (Recommended)

```env
LLM_PROVIDER=anthropic
LLM_MODEL=claude-opus-4-5
ANTHROPIC_API_KEY=sk-ant-api03-...
```

Available models: `claude-opus-4-5`, `claude-3-5-sonnet-20241022`, `claude-3-haiku-20240307`

### OpenAI

```env
LLM_PROVIDER=openai
LLM_MODEL=gpt-4o
OPENAI_API_KEY=sk-...
```

Available models: `gpt-4o`, `gpt-4o-mini`, `gpt-4-turbo`

### Google Gemini

```env
LLM_PROVIDER=gemini
LLM_MODEL=gemini/gemini-2.0-flash
GEMINI_API_KEY=AIza...
```

### Ollama (Local, No API Key)

```env
LLM_PROVIDER=ollama
LLM_MODEL=ollama/llama3.1:8b
OLLAMA_BASE_URL=http://localhost:11434
```

Pull the model first: `ollama pull llama3.1:8b`

### Azure OpenAI

```env
LLM_PROVIDER=azure
LLM_MODEL=azure/gpt-4o
AZURE_API_KEY=...
AZURE_API_BASE=https://your-resource.openai.azure.com
AZURE_API_VERSION=2024-02-01
```

### Fallback Cascade

Configure automatic failover when the primary provider fails:

```env
# Tries GPT-4o-mini first, then Gemini Flash
LLM_FALLBACK_CASCADE=gpt-4o-mini,gemini/gemini-2.0-flash
```

---

## 6. Connectors

Connectors link the platform to external systems. Once configured, the linked skills become available automatically.

### Available Connectors

| System | Auth Type | Skills Unlocked |
|---|---|---|
| GitHub | Bearer Token (PAT) | 14 skills — PRs, issues, code search, branches |
| GitLab | API Key (PRIVATE-TOKEN) | 8 skills — pipelines, MRs, variables |
| Jira | Basic (Email + API Token) | 7 skills — epics, stories, tickets, transitions |
| Slack | Bot Token (xoxb-) | 1 skill — send messages |
| Custom REST | Bearer / API Key / Basic | Any HTTP endpoint |

### Configure GitHub

```bash
curl -X POST http://localhost:8000/api/v1/connectors \
  -H "Content-Type: application/json" \
  -d '{
    "name": "github",
    "type": "rest",
    "base_url": "https://api.github.com",
    "auth_type": "bearer",
    "credentials": {"token": "ghp_your_pat_here"},
    "headers": {
      "Accept": "application/vnd.github.v3+json",
      "X-GitHub-Api-Version": "2022-11-28"
    }
  }'
```

Or via MCP (in your IDE):
```
@agentos configure github with token ghp_...
```

### Configure Jira

```bash
curl -X POST http://localhost:8000/api/v1/connectors \
  -H "Content-Type: application/json" \
  -d '{
    "name": "jira",
    "type": "rest",
    "base_url": "https://your-org.atlassian.net",
    "auth_type": "basic",
    "credentials": {
      "username": "your.email@company.com",
      "password": "your-jira-api-token"
    }
  }'
```

### Configure GitLab

```bash
curl -X POST http://localhost:8000/api/v1/connectors \
  -H "Content-Type: application/json" \
  -d '{
    "name": "gitlab",
    "type": "rest",
    "base_url": "https://gitlab.com/api/v4",
    "auth_type": "api_key",
    "credentials": {
      "api_key": "your-personal-access-token",
      "header_name": "PRIVATE-TOKEN"
    }
  }'
```

### Connector Management

```bash
GET  /api/v1/connectors                    # List all connectors
GET  /api/v1/connectors/templates          # Pre-filled templates
POST /api/v1/connectors                    # Create a connector
GET  /api/v1/connectors/{id}/test          # Test connector (verify credentials)
PUT  /api/v1/connectors/{id}              # Update credentials
DELETE /api/v1/connectors/{id}            # Remove connector
```

---

## 7. MCP & IDE Setup

The Model Context Protocol (MCP) server exposes all AgentOS skills as native tools in any AI coding IDE. Configure once — all 35+ skills appear in your IDE automatically.

### Step 1: Get Your Config Snippet

```bash
curl http://localhost:8000/api/v1/mcp/config
```

This returns the exact JSON to paste into your IDE.

### Step 2: Configure Your IDE

**VS Code** — create `.vscode/mcp.json`:

```json
{
  "servers": {
    "agentos": {
      "type": "sse",
      "url": "http://localhost:8000/mcp/sse"
    }
  }
}
```

**Cursor** — create `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "agentos": {
      "type": "sse",
      "url": "http://your-server:8000/mcp/sse"
    }
  }
}
```

**Windsurf** — create `.windsurf/mcp.json`:

```json
{
  "mcpServers": {
    "agentos": {
      "command": "sse",
      "url": "http://your-server:8000/mcp/sse"
    }
  }
}
```

**Claude Desktop** — edit `claude_desktop_config.json`:

```bash
curl http://localhost:8000/api/v1/mcp/config
# Copy the "claude_desktop" section into:
# macOS: ~/Library/Application Support/Claude/claude_desktop_config.json
# Windows: %APPDATA%\Claude\claude_desktop_config.json
```

> **Remote server**: Replace `localhost:8000` with your production server URL (e.g., `https://agentos.company.com`).

### Available MCP Tools

After connecting, these tools appear in your IDE's AI assistant:

| Tool | Description |
|---|---|
| `run_agent` | Run any goal through the full agent pipeline |
| `generate_code` | Generate code from any generative skill, write files to workspace |
| `list_generative_skills` | See all code-generation skills and their parameters |
| `install_skill_pack` | Install skill definition files into your IDE project |
| `list_skill_packs` | Browse available skill packs |
| `suggest_skill` | Match a vague goal to the best skill + request missing params |
| `list_skills` | List all 35+ registered skills |
| `configure_github` | One-step GitHub PAT connector setup |
| `list_connectors` | View configured connectors |
| `get_task_status` | Check status of a running task |
| `get_metrics` | Platform run statistics |

### MCP Server Endpoints

```
GET  /mcp/sse           # SSE server — connect IDEs here
POST /mcp               # JSON-RPC endpoint (stdio transport)
GET  /api/v1/mcp/config # Get IDE config snippets
GET  /api/v1/mcp/servers # List connected MCP servers
GET  /api/v1/mcp/skills  # Skills exposed via MCP
```

---

## 8. Running Agents

### Simple Run (Blocking)

```bash
curl -X POST http://localhost:8000/api/v1/run \
  -H "Content-Type: application/json" \
  -d '{
    "goal": "List the top 5 JavaScript frameworks in 2026",
    "user_id": "dev-001",
    "user_roles": ["USER", "LEAD"]
  }'
```

### Streaming Run (Recommended for UI/IDE)

Emits real-time events as the agent works:

```bash
curl -N -X POST http://localhost:8000/api/v1/run/stream \
  -H "Content-Type: application/json" \
  -d '{"goal": "Generate a GitLab CI pipeline for a Node.js service"}'
```

**SSE Event Types:**

| Event | Payload | When |
|---|---|---|
| `status` | `{message, phase}` | Progress updates during agent execution |
| `needs_input` | `{questions[], matched_skill, session_id}` | Skill needs required parameters |
| `complete` | `{result, session_id, trace_id, agent_type}` | Run finished successfully |
| `error` | `{message}` | Run failed |

### Human-in-the-Loop Approval

When the planner detects destructive operations (deployments, deletions, etc.), it pauses for human review:

```bash
# Approve a paused run
curl -X POST http://localhost:8000/api/v1/run/{session_id}/approve

# Reject a paused run
curl -X POST http://localhost:8000/api/v1/run/{session_id}/reject \
  -H "Content-Type: application/json" \
  -d '{"reason": "Wrong environment targeted"}'
```

### Task Management

Long-running operations are persisted as tasks:

```bash
GET    /api/v1/tasks              # List all tasks
POST   /api/v1/tasks              # Create a task directly
GET    /api/v1/tasks/{id}         # Get task status and result
DELETE /api/v1/tasks/{id}         # Delete a task
```

---

## 9. Skills & Skill Store

### Built-in Skills

| Skill | Description | Parameters |
|---|---|---|
| `read_file` | Read a file | `path` |
| `write_file` | Write content to file | `path`, `content` |
| `web_search` | Search the web | `query` |
| `execute_python` | Run Python code | `code` |
| `summarise_text` | Summarise with LLM | `text`, `max_length` |

### GitHub Skills (requires GitHub connector)

| Skill | Description |
|---|---|
| `github_list_prs` | List open pull requests |
| `github_create_pr` | Open a new PR |
| `github_get_pr_diff` | Get PR diff content |
| `github_post_pr_review` | Post a review comment |
| `github_create_issue` | Create an issue |
| `github_create_branch` | Create a branch |
| `github_search_code` | Search code across repos |
| `github_get_file_content` | Read a file from GitHub |

### .NET / CQRS Skills

| Skill | Description |
|---|---|
| `scaffold_dotnet_cqrs_service` | Full .NET 9 CQRS solution (65 files) |
| `generate_dotnet_app` | .NET app from plain-English description |

### DevOps Skills

| Skill | Description |
|---|---|
| `generate_helm_chart` | Helm chart for any service |
| `generate_hpa_config` | Kubernetes HPA manifest |
| `generate_kong_ingress` | Kong ingress config |
| `generate_gitlab_pipeline` | GitLab CI YAML |
| `generate_gitlab_pipeline_variables` | Pipeline variable definitions |

### Keycloak Skills

| Skill | Description |
|---|---|
| `create_keycloak_realm` | Create a Keycloak realm |
| `add_keycloak_client` | Add an OAuth2 client |
| `configure_realm_roles_and_groups` | Set up RBAC |

### Testing Skills

| Skill | Description |
|---|---|
| `scaffold_playwright_project` | Full Playwright E2E test suite |
| `generate_page_object` | Page Object Model classes |
| `generate_api_contract_tests` | API contract tests |
| `generate_k6_load_test` | k6 load test scripts |

### Building Custom Skills

**From Description (AI-generated):**

```bash
POST /api/v1/store/build/from-description
{
  "description": "A skill that sends a Slack alert when a deployment fails, including the error message and deployment target",
  "category": "devops"
}
```

**From Form (structured):**

```bash
POST /api/v1/store/build/from-form
{
  "name": "create_deployment",
  "description": "Create a Kubernetes deployment",
  "parameters": [
    {"name": "namespace", "type": "string", "required": true},
    {"name": "image", "type": "string", "required": true},
    {"name": "replicas", "type": "integer", "required": false, "default": 2}
  ]
}
```

**From OpenAPI Spec:**

```bash
POST /api/v1/store/build/from-openapi
{
  "openapi_url": "https://api.myservice.com/openapi.json",
  "base_url": "https://api.myservice.com",
  "auth_type": "bearer"
}
```

**From Python Function:**

```bash
POST /api/v1/store/build/from-python
{
  "code": "async def send_alert(message: str, channel: str = '#general') -> str:\n    # skill implementation\n    return f'Alert sent to {channel}: {message}'",
  "name": "send_custom_alert",
  "description": "Send a custom alert to a Slack channel"
}
```

### Skill Store Endpoints

```bash
GET  /api/v1/store/skills                     # Browse all skills
GET  /api/v1/store/skills?search=github       # Search skills
GET  /api/v1/store/skills?category=devops     # Filter by category
GET  /api/v1/store/skills/{name}              # Full skill details
POST /api/v1/store/skills/{name}/test         # Test a skill
POST /api/v1/store/skills/{name}/uninstall    # Remove a skill
GET  /api/v1/store/analytics                  # Usage statistics
```

---

## 10. Skill Packs — IDE Installation

A skill pack installs **skill definition files** into your IDE project directories so your AI assistant natively understands and can invoke platform skills — without installing the AgentOS client locally.

> **Key distinction:** Skill packs install knowledge about skills (SKILL.md files, .mdc rules) — not application code. The IDE learns what skills exist and how to call them.

### Available Skill Packs

| Pack ID | Skills | Contents |
|---|---|---|
| `dotnet-cqrs` | 2 | .NET CQRS scaffold + generator |
| `github` | 14 | Full GitHub integration skills |
| `gitlab-ci` | 8 | GitLab pipeline management |
| `keycloak` | 3 | IAM, OAuth2, realm configuration |
| `helm-k8s` | 3 | Helm charts, HPA, Kong ingress |
| `playwright` | 4 | E2E tests, page objects, k6 load tests |
| `jira` | 7 | Full Jira project management |
| `devops-full` | 11 | All DevOps skills combined |
| `builtin` | 5 | File, search, Python, summarise |

### Install via IDE (MCP — Recommended)

Ask your AI assistant:

```
"install the dotnet-cqrs skill pack into this project"
"@agentos install skill pack keycloak"
"I need GitHub skills in my IDE"
"install devops-full skill pack"
```

The IDE AI calls `install_skill_pack("dotnet-cqrs")` → server returns file list → IDE creates files.

### Install via ZIP (Remote Server)

```bash
# Download
curl -o dotnet-skills.zip \
  https://your-server:8000/api/v1/store/skill-packs/dotnet-cqrs/download

# Extract to project root
unzip dotnet-skills.zip -d ./my-project/
```

### Install via JSON Manifest (CI/CD)

```bash
curl https://your-server:8000/api/v1/store/skill-packs/dotnet-cqrs/manifest
# Returns: {"files": [{"path": "...", "content": "..."}, ...]}
```

### Files Created Per Skill Pack

| IDE | Directory | File |
|---|---|---|
| VS Code (Copilot) | `.github/skills/<name>/` | `SKILL.md` |
| All IDEs | `.github/instructions/` | `agentos.instructions.md` |
| Cursor | `.cursor/rules/` | `<name>.mdc` |
| Windsurf | `.windsurf/rules/` | `<name>.md` |
| Codex (OpenAI) | `.codex/` | `<name>.md` |
| Claude Code | `.claude/skills/<name>/` | `SKILL.md` |
| Index | `.agentos/skill-packs/` | `README.md` |

### Skill Pack Endpoints

```bash
GET /api/v1/store/skill-packs                        # List all packs
GET /api/v1/store/skill-packs/{id}                   # Pack details + file count
GET /api/v1/store/skill-packs/{id}/manifest          # JSON file tree
GET /api/v1/store/skill-packs/{id}/manifest?ide=vscode  # Filter to one IDE
GET /api/v1/store/skill-packs/{id}/download          # ZIP download
GET /api/v1/store/skill-packs/{id}/download?ide=cursor  # IDE-specific ZIP
```

---

## 11. Code Generation

The Code Generator is a **platform-level feature** — not tied to any individual skill. Any skill in `developer-tools`, `devops`, `infrastructure`, or `testing` categories automatically becomes a generative skill.

### Remote-Safe Design

```
Server (remote or local)
    ↓
Skill runs in dry-run mode (output_dir="")
    ↓
Files generated IN MEMORY on server
    ↓
Delivered as:
  ├── ZIP download (remote-safe)
  ├── JSON manifest (CI/CD safe)
  ├── MCP file list (IDE AI writes files)
  └── Direct disk write (local server only)
```

### Generative Skills (26 total)

```bash
GET /api/v1/generate/skills
# Returns all generative skills with their parameters
```

### Method 1: IDE via MCP (Best Developer Experience)

```
# In VS Code / Cursor / Windsurf:
"generate a .NET CQRS service for dangerous goods management"
"scaffold a Helm chart for my orders API"
"create Playwright tests for the login flow"
"generate a GitLab CI pipeline for a Python service"
```

The IDE's AI assistant calls `generate_code` → server generates in-memory → IDE writes files.

### Method 2: ZIP Download (Remote Server)

```bash
curl -X POST http://localhost:8000/api/v1/generate/download \
  -H "Content-Type: application/json" \
  -d '{
    "skill_name": "scaffold_dotnet_cqrs_service",
    "params": {
      "service_name": "DangerousGoodsDeclaration",
      "namespace": "AdPorts.Cargo.DGD",
      "entities": "Declaration,Consignment,Package",
      "database": "postgres"
    }
  }' -o DGD-service.zip

unzip DGD-service.zip -d C:/Projects/
```

### Method 3: JSON Preview (Inspect Before Creating)

```bash
curl -X POST http://localhost:8000/api/v1/generate/preview \
  -H "Content-Type: application/json" \
  -d '{
    "skill_name": "generate_helm_chart",
    "params": {"chart_name": "orders-api", "namespace": "production"}
  }'
# {"file_count": 12, "files": [{"path": "Chart.yaml", "content": "..."}]}
```

### What `scaffold_dotnet_cqrs_service` Generates (65 files)

- **Solution**: `.sln`, `global.json`, `.editorconfig`
- **Domain**: `BaseEntity.cs`, entities, interfaces, exceptions, value objects
- **Application**: CQRS commands/queries, MediatR handlers, FluentValidation validators, AutoMapper profiles, DTOs
- **Infrastructure**: EF Core DbContext, repositories, JWT service, DI registration
- **API**: Controllers, `Program.cs`, middleware, `appsettings.json`, Swagger config
- **Tests**: xUnit unit tests (Moq + FluentAssertions), integration tests (WebApplicationFactory)
- **DevOps**: `Dockerfile`, `docker-compose.yml`, GitLab CI pipeline, `.gitignore`, `README.md`

### Code Generation Endpoints

```bash
GET  /api/v1/generate/skills         # List generative skills + parameters
POST /api/v1/generate/preview        # Dry-run — JSON file tree
POST /api/v1/generate/download       # Stream as ZIP (remote-safe)
POST /api/v1/generate/mcp-files      # File list for IDE AI to write
POST /api/v1/generate/local          # Write to local path (local server only)
```

---

## 12. Clarification Flow

The platform automatically detects when a goal matches a skill that needs more information — and asks the right questions before running.

### Flow

```
Developer types vague goal
    ↓
Platform matches skill (keyword + word-overlap scoring)
    ↓
Detects required parameters are missing
    ↓
Emits: event: needs_input {questions[], session_id, matched_skill}
    ↓
Developer fills in answers
    ↓
POST /api/v1/run/clarify → run continues with enriched goal
```

### Via MCP (`suggest_skill` tool)

```
# Developer says:
"I want to scaffold a dotnet microservice"

# Platform responds:
{
  "matched": true,
  "skill": "scaffold_dotnet_cqrs_service",
  "required_parameters": [
    {"key": "service_name", "example": "DangerousGoodsDeclaration"},
    {"key": "namespace",    "example": "AdPorts.Cargo.DGD"},
    {"key": "entities",     "example": "Declaration,Consignment"},
    {"key": "database",     "example": "postgres"}
  ]
}
```

### Via REST API

```bash
# Step 1: Run → get needs_input event
curl -N -X POST http://localhost:8000/api/v1/run/stream \
  -d '{"goal": "scaffold a dotnet service"}'

# Response event: needs_input
# {"session_id": "abc123", "questions": [...], "matched_skill": "scaffold_dotnet_cqrs_service"}

# Step 2: Submit answers
curl -X POST http://localhost:8000/api/v1/run/clarify \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "abc123",
    "answers": {
      "service_name": "OrderService",
      "namespace": "AdPorts.Orders",
      "entities": "Order,OrderItem,Customer",
      "database": "postgres"
    }
  }'
```

---

## 13. Projects & AI Pipeline

Submit a requirements document and AgentOS plans, architects, and tracks a full software project through defined stages.

### Pipeline Stages

| Stage | Description |
|---|---|
| `INTAKE` | Requirements analysis, stakeholder identification |
| `ARCHITECTURE` | System design, technology selection, architectural patterns |
| `DESIGN` | Database schema, API contracts, UI wireframes |
| `IMPLEMENTATION` | Code generation, infrastructure provisioning |
| `TESTING` | Test suite generation, quality gates |
| `DEPLOYMENT` | Dockerfile, CI/CD pipeline, K8s manifests |
| `MONITORING` | Observability setup, alerting configuration |

### Supported Architecture Patterns

- Microservices
- Monolith
- Event-driven
- Serverless
- CQRS + Event Sourcing

### Submit a Project

```bash
curl -X POST http://localhost:8000/api/v1/projects/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "document": "We need a Dangerous Goods Declaration module for AD Ports cargo management. It should handle Declaration, Consignment, and Package entities. Requires JWT auth, PostgreSQL database, and REST API with Swagger documentation.",
    "pattern": "microservices"
  }'
```

### Project Workflow

```bash
# List projects
GET /api/v1/projects

# Get project details
GET /api/v1/projects/{id}

# View pipeline stage status
GET /api/v1/projects/{id}/stages

# Approve current stage → advance to next
POST /api/v1/projects/{id}/approve

# Reject and provide feedback
POST /api/v1/projects/{id}/reject

# Download generated artifacts
GET /api/v1/projects/{id}/artifacts
GET /api/v1/projects/{id}/artifacts/{artifact_id}

# Portfolio health dashboard
GET /api/v1/portfolio/health
```

---

## 14. Agent Store

Create custom agents with specific capabilities, personas, and tool restrictions. Store and reuse them across the platform.

### Create a Custom Agent

```bash
curl -X POST http://localhost:8000/api/v1/agents \
  -H "Content-Type: application/json" \
  -d '{
    "name": "DevOps Engineer",
    "description": "Senior DevOps specialist for GitLab CI/CD and Kubernetes",
    "agent_type": "autonomous",
    "capabilities": [
      "generate_gitlab_pipeline",
      "generate_helm_chart",
      "generate_hpa_config",
      "generate_kong_ingress"
    ],
    "persona": "You are a senior DevOps engineer at AD Ports. Follow GitLab CI best practices. Always include health checks and resource limits in K8s manifests."
  }'
```

### Run a Stored Agent

```bash
curl -X POST http://localhost:8000/api/v1/agents/{agent_id}/run \
  -H "Content-Type: application/json" \
  -d '{"goal": "Create a CI/CD pipeline for the Orders microservice with staging and production environments"}'
```

### Agent Handoffs

Agents can hand off to other agents when specialized knowledge is needed:

```bash
# View handoff history
GET /api/v1/agents/handoffs

# Trigger manual handoff
POST /api/v1/agents/{agent_id}/handoff
{"target_agent_id": "other-agent-id", "reason": "Specialist knowledge needed"}
```

### Agent Endpoints

```bash
GET    /api/v1/agents              # List all agents
GET    /api/v1/agents/{id}         # Get agent details
POST   /api/v1/agents              # Create agent
PUT    /api/v1/agents/{id}         # Update agent
DELETE /api/v1/agents/{id}         # Remove agent
POST   /api/v1/agents/{id}/run     # Run agent with goal
GET    /api/v1/agents/{id}/runs    # View run history
GET    /api/v1/agents/handoffs     # Handoff history
```

---

## 15. PR Review Agent

Automated pull request analysis with configurable quality scoring and merge gating.

### Review Modes

| Mode | Behavior | When to Use |
|---|---|---|
| `advisory` | Posts review comment, never blocks merge | Teams starting with the platform |
| `partial-block` | Blocks merge if quality score below threshold | Quality-conscious teams |
| `full-gate` | Required status check — CI fails below threshold | Regulated/compliance environments |

### Quality Score

Scores are 1–10, covering:
- Code structure and patterns
- Security vulnerabilities
- Test coverage signals
- Documentation quality
- Performance considerations

### Submit a PR for Review

```bash
curl -X POST http://localhost:8000/api/v1/pr-review \
  -H "Content-Type: application/json" \
  -d '{
    "pr_url": "https://github.com/owner/repo/pull/42",
    "pr_title": "Add order management endpoints",
    "pr_description": "Adds CRUD endpoints for Order management",
    "diff": "--- a/src/OrdersController.cs\n+++ b/src/OrdersController.cs\n...",
    "threshold": 7.0,
    "mode": "advisory"
  }'
```

### Automatic Review via GitHub Webhook

```
GitHub Repo Settings → Webhooks → Add webhook:
  Payload URL:  https://your-server:8000/api/v1/webhook
  Content type: application/json
  Events:       Pull requests
```

AgentOS reviews every new PR automatically and posts a review comment.

### Review History

```bash
GET /api/v1/pr-reviews
GET /api/v1/pr-reviews?project_id=my-project&limit=20
```

---

## 16. Feedback & Memory

Collect structured feedback on every agent run and build semantic memory that improves performance over time.

### Submit Feedback

```bash
curl -X POST http://localhost:8000/api/v1/feedback \
  -H "Content-Type: application/json" \
  -d '{
    "session_id": "abc123",
    "trace_id": "langfuse-trace-id",
    "score": 4,
    "thumbs": "up",
    "tags": ["accurate", "fast", "comprehensive"],
    "comment": "Great result, but could include more test coverage examples",
    "agent_type": "autonomous"
  }'
```

### Feedback Fields

| Field | Type | Description |
|---|---|---|
| `session_id` | string | Run session identifier |
| `trace_id` | string | Langfuse trace ID for LLM linking |
| `score` | int (1–5) | Quality score |
| `thumbs` | "up" / "down" | Quick rating |
| `tags` | string[] | Quality tags (accurate, fast, verbose, incomplete...) |
| `comment` | string | Free-text feedback |
| `agent_type` | string | autonomous / assistant / pipeline / event |

### How Feedback Drives Learning

1. All feedback stored in Postgres `user_feedback` table
2. Linked to Langfuse traces for LLM call attribution
3. **Score ≤ 2 (negative)** → stored as semantic memory → agent avoids similar responses in future runs
4. Analytics updated in real-time

### Feedback Analytics

```bash
GET /api/v1/feedback/analytics
# Returns:
# {
#   "avg_score": 4.2,
#   "total_feedback": 847,
#   "by_agent_type": {"autonomous": 3.9, "pipeline": 4.5},
#   "top_tags": ["accurate", "fast", "helpful"],
#   "trend_7d": [...]
# }
```

### Semantic Memory

```bash
# View memory for a user/session
GET /api/v1/memory/{user_id}

# Clear memory (fresh start)
DELETE /api/v1/memory/{user_id}
```

Memory is injected before each agent run — agents learn from past negative experiences automatically.

---

## 17. Observability

### Platform Metrics

```bash
curl http://localhost:8000/api/v1/metrics
# {
#   "total_runs": 1247,
#   "success_rate": 0.94,
#   "avg_latency_ms": 2840,
#   "skill_calls": {"scaffold_dotnet_cqrs_service": 89, "github_list_prs": 203},
#   "cost_usd_total": 14.72,
#   "active_agents": 5
# }
```

### Health Check

```bash
GET /health
# {"status":"ok","redis":true,"postgres":true,"skills":35,"llm":"anthropic/claude-opus-4-5"}
```

### Langfuse Integration

Every LLM call is automatically traced — input/output tokens, cost, model, feedback score:

```env
LANGFUSE_PUBLIC_KEY=pk-lf-...
LANGFUSE_SECRET_KEY=sk-lf-...
LANGFUSE_HOST=https://cloud.langfuse.com
```

View traces at: https://cloud.langfuse.com

### OpenTelemetry

```env
OTEL_ENDPOINT=http://localhost:4317
```

Exports traces and metrics to: Jaeger, Grafana Tempo, Datadog, AWS X-Ray, New Relic.

---

## 18. Full API Reference

### Agent Execution

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/run` | Run agent (blocking) |
| POST | `/api/v1/run/stream` | Run with real-time SSE |
| POST | `/api/v1/run/clarify` | Continue after clarification |
| POST | `/api/v1/run/clarify/stream` | Continue (streaming) |
| POST | `/api/v1/run/{session_id}/approve` | Approve paused run |
| POST | `/api/v1/run/{session_id}/reject` | Reject paused run |

### Skills

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/skills` | List all skills |
| GET | `/api/v1/skill-groups` | Skill groups |
| GET | `/api/v1/store/skills` | Browse Skill Store |
| GET | `/api/v1/store/skills/{name}` | Skill details |
| POST | `/api/v1/store/skills/{name}/test` | Test skill |
| POST | `/api/v1/store/build/from-form` | Build from form |
| POST | `/api/v1/store/build/from-description` | Build from description |
| POST | `/api/v1/store/build/from-openapi` | Import from OpenAPI |
| POST | `/api/v1/store/build/from-python` | Register Python function |
| GET | `/api/v1/store/analytics` | Usage analytics |

### Code Generation

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/generate/skills` | List generative skills |
| POST | `/api/v1/generate/preview` | Dry-run — JSON file tree |
| POST | `/api/v1/generate/download` | Stream as ZIP |
| POST | `/api/v1/generate/mcp-files` | File list for IDE AI |
| POST | `/api/v1/generate/local` | Write to local path |

### Skill Packs

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/store/skill-packs` | List all packs |
| GET | `/api/v1/store/skill-packs/{id}` | Pack details |
| GET | `/api/v1/store/skill-packs/{id}/manifest` | JSON file tree |
| GET | `/api/v1/store/skill-packs/{id}/download` | ZIP download |

### Connectors

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/connectors` | List connectors |
| POST | `/api/v1/connectors` | Create connector |
| PUT | `/api/v1/connectors/{id}` | Update credentials |
| GET | `/api/v1/connectors/{id}/test` | Test connector |
| DELETE | `/api/v1/connectors/{id}` | Remove connector |
| GET | `/api/v1/connectors/templates` | Pre-filled templates |

### Agents

| Method | Endpoint | Description |
|---|---|---|
| GET | `/api/v1/agents` | List agents |
| POST | `/api/v1/agents` | Create agent |
| GET | `/api/v1/agents/{id}` | Agent details |
| PUT | `/api/v1/agents/{id}` | Update agent |
| DELETE | `/api/v1/agents/{id}` | Remove agent |
| POST | `/api/v1/agents/{id}/run` | Run agent |
| GET | `/api/v1/agents/{id}/runs` | Run history |
| GET | `/api/v1/agents/handoffs` | Handoff history |

### Projects

| Method | Endpoint | Description |
|---|---|---|
| POST | `/api/v1/projects/analyze` | Analyze requirements |
| GET | `/api/v1/projects` | List projects |
| GET | `/api/v1/projects/{id}` | Project details |
| GET | `/api/v1/projects/{id}/stages` | Pipeline stage status |
| POST | `/api/v1/projects/{id}/approve` | Approve stage |
| GET | `/api/v1/projects/{id}/artifacts` | Download artifacts |
| GET | `/api/v1/portfolio/health` | Portfolio dashboard |

### Admin & Observability

| Method | Endpoint | Description |
|---|---|---|
| GET | `/health` | Platform health |
| GET | `/api/v1/metrics` | Run statistics |
| GET | `/api/v1/config/llm` | Current LLM config |
| POST | `/api/v1/config/llm` | Switch LLM at runtime |
| POST | `/api/v1/feedback` | Submit feedback |
| GET | `/api/v1/feedback/analytics` | Feedback analytics |
| GET | `/api/v1/memory/{user_id}` | User memory |
| DELETE | `/api/v1/memory/{user_id}` | Clear memory |
| GET | `/api/v1/standards` | Coding standards |
| POST | `/api/v1/standards` | Add standard |
| DELETE | `/api/v1/standards/{id}` | Remove standard |
| GET | `/api/v1/mcp/config` | IDE config snippets |
| GET | `/mcp/sse` | MCP SSE server |

---

## 19. Environment Variables

| Variable | Default | Description |
|---|---|---|
| `LLM_PROVIDER` | `anthropic` | `anthropic` \| `openai` \| `gemini` \| `ollama` \| `azure` \| `bedrock` |
| `LLM_MODEL` | `claude-opus-4-5` | Model name for selected provider |
| `ANTHROPIC_API_KEY` | — | Anthropic API key (`sk-ant-...`) |
| `OPENAI_API_KEY` | — | OpenAI API key (`sk-...`) |
| `GEMINI_API_KEY` | — | Google Gemini API key |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL |
| `LLM_FALLBACK_CASCADE` | `""` | Comma-separated fallback models |
| `POSTGRES_URL` | — | PostgreSQL connection string |
| `REDIS_URL` | `redis://localhost:6379` | Redis URL |
| `LANGFUSE_PUBLIC_KEY` | — | Langfuse public key |
| `LANGFUSE_SECRET_KEY` | — | Langfuse secret key |
| `LANGFUSE_HOST` | `https://cloud.langfuse.com` | Langfuse host |
| `OTEL_ENDPOINT` | `http://localhost:4317` | OpenTelemetry collector |
| `GITHUB_TOKEN` | — | GitHub PAT for auto-connector |
| `JIRA_URL` | — | Jira base URL |
| `JIRA_TOKEN` | — | Jira API token |
| `SLACK_BOT_TOKEN` | — | Slack bot token (`xoxb-...`) |
| `MCP_ENABLED_SERVERS` | `filesystem` | Auto-connect MCP servers |
| `MCP_FILESYSTEM_ROOT` | — | Filesystem MCP root path |
| `BRAVE_API_KEY` | — | Brave Search for web_search skill |
| `MAX_COST_PER_RUN_USD` | `0.50` | Cost cap per run |
| `MAX_TOKENS_PER_RUN` | `100000` | Token limit per run |
| `ENABLE_PII_REDACTION` | `true` | Auto-redact PII |
| `USE_LANGGRAPH` | `false` | LangGraph execution (experimental) |

---

## 20. Deployment

### Docker Compose (Recommended)

```yaml
# docker-compose.yml
version: '3.9'
services:
  api:
    build: .
    ports:
      - "8000:8000"
    env_file: config/.env
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy

  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: agentdb
      POSTGRES_USER: agentos
      POSTGRES_PASSWORD: secure-password-here
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U agentos"]
      interval: 10s

  redis:
    image: redis:7-alpine
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
```

```bash
docker-compose up -d
curl http://localhost:8000/health
```

### Production Checklist

- [ ] Strong `POSTGRES_URL` password
- [ ] At least one LLM API key set
- [ ] `LANGFUSE_*` keys for production LLM tracing
- [ ] `MAX_COST_PER_RUN_USD` set appropriately
- [ ] `ENABLE_PII_REDACTION=true` in regulated environments
- [ ] `BRAVE_API_KEY` set for real web search
- [ ] TLS termination via Nginx or Traefik reverse proxy
- [ ] IDE MCP configs pointing to public HTTPS URL
- [ ] Health check endpoint monitored (`GET /health`)

### Remote Server + IDE Connection

When AgentOS runs on a remote server:

| Feature | Method |
|---|---|
| Install skill packs | MCP `install_skill_pack` tool or ZIP download |
| Generate code | MCP `generate_code` tool or `POST /api/v1/generate/download` |
| Run agents | `POST /api/v1/run` or via IDE MCP connection |
| Browse skills | `GET /api/v1/store/skills` or Skill Store UI |

> **Important:** `POST /api/v1/generate/local` writes to the **server's** filesystem. Use `/generate/download` (ZIP) or `/generate/mcp-files` for remote code delivery to the developer's machine.

---

*AgentOS Platform — Built for developer teams who need AI agents that work everywhere.*
